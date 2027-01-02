"""Deterministic content scoring. Organizer-only; formal scoring requires audited labels."""
import argparse,json,math
from pathlib import Path
import numpy as np
from scipy.optimize import linear_sum_assignment
from interval_iou import interval_iou
CLASSES=('impact','friction')
def distance(t,a,b):return max(a-t,0,t-b)
def split_ignore(event,ignore):
    parts=[dict(event)]
    for a,b in sorted(ignore):
        nxt=[]
        for p in parts:
            if p['end']<=a or p['start']>=b:nxt.append(p);continue
            if p['start']<a:nxt.append(dict(p,end=a))
            if p['end']>b:nxt.append(dict(p,start=b))
        parts=nxt
    return parts
def event_match(gt,pred):
    if not gt or not pred:return []
    cost=np.full((len(gt),len(pred)),1e6)
    for i,g in enumerate(gt):
        d=(g['end_min']+g['end_max']-g['start_min']-g['start_max'])/2
        for j,p in enumerate(pred):
            ds=distance(p['start'],g['start_min'],g['start_max']);de=distance(p['end'],g['end_min'],g['end_max'])
            if ds<=.300000001 and de<=max(.3,.2*d)+1e-9:cost[i,j]=-(min(len(gt),len(pred))+1)-boundary_q(g,p)
    ii,jj=linear_sum_assignment(cost)
    return [(int(i),int(j)) for i,j in zip(ii,jj) if cost[i,j]<0]
def boundary_q(g,p):
    reference = [(g['start_min']+g['start_max'])/2, (g['end_min']+g['end_max'])/2]
    return interval_iou([reference], [[p['start'],p['end']]])

def score(reference, predictions, require_audit=True, engineering_gate=None):
    pending=[];details=[];fs=[];rs=[];bs=[];negative={'other_object_sound':[],'silent_target_action':[]}
    if reference.get('audit_status')!='approved':pending.append('reference audit not approved')
    for query in reference['queries']:
        qid=query['query_id'];duration=query['duration_seconds'];prediction=predictions[qid]
        if query.get('audit_status')!='approved' or query.get('annotation_complete') is not True:pending.append(f'{qid}: query annotation not complete and approved')
        assert prediction['query_id']==qid
        assert abs(round((prediction['duration_seconds']-duration)*1_000_000)) <= 50_000
        pp=[];ids=set()
        for p in prediction['events']:
            assert p['event_id'] not in ids;ids.add(p['event_id'])
            assert p['class'] in CLASSES
            assert all(isinstance(p[k],(int,float)) and math.isfinite(p[k]) for k in ['start','end','confidence'])
            assert 0<=p['start']<p['end'] and round((p['end']-duration)*1_000_000) <= 20_000 and 0<=p['confidence']<=1
            pp.extend(split_ignore(p,query.get('ignore',[])))
        gt=query['events']
        for g in gt:
            assert g['class'] in CLASSES
            if g.get('audit_status')!='approved':pending.append(f'{qid}: event not approved')
            assert 0<=g['start_min']<=g['start_max']<g['end_min']<=g['end_max']<=duration
            assert g['start_max']-g['start_min']<=.300001 and g['end_max']-g['end_min']<=.300001
        for cls in CLASSES:
            gg=[g for g in gt if g['class']==cls];pred=[p for p in pp if p['class']==cls];pairs=event_match(gg,pred)
            tp=len(pairs);fp=len(pred)-tp;fn=len(gg)-tp;f=2*tp/(2*tp+fp+fn) if tp+fp+fn else None
            recall=tp/len(gg) if gg else None
            b=float(np.mean([boundary_q(gg[i],pred[j]) for i,j in pairs])) if pairs else 0
            if f is not None:fs.append(f)
            if recall is not None:rs.append(recall);bs.append(b)
            details.append({'query_id':qid,'class':cls,'TP':tp,'FP':fp,'FN':fn,'F1':f,'recall':recall,'boundary':b,'matches':[{'reference_id':gg[i]['event_id'],'prediction_id':pred[j]['event_id'],'boundary_iou':boundary_q(gg[i],pred[j])} for i,j in pairs]})
        for neg in query.get('negative_windows',[]):
            if neg.get('audit_status')!='approved':pending.append(f'{qid}: negative not approved')
            kind=neg['kind'];assert kind in negative
            bad=any(neg['start']<=p['start']<neg['end'] or min(neg['end'],p['end'])-max(neg['start'],p['start'])>.15 for p in pp)
            negative[kind].append(int(not bad))
    if not fs or not rs:pending.append('no scorable positive events')
    if any(not x for x in negative.values()):pending.append('both audited negative groups are required')
    mean=lambda x:float(np.mean(x)) if x else 0.
    F=mean(fs);R=mean(rs);B=mean(bs);N=mean([mean(v) for v in negative.values()]);total=70*F+20*R*N+10*R*B
    return {'formal_total':round(total,4) if not pending and engineering_gate is True else None,'content_total':round(total,4) if not pending else None,'diagnostic_total':round(total,4) if not require_audit or not pending else None,'engineering_gate':engineering_gate,'status':('SCORED' if engineering_gate is True else 'SCORABLE_PENDING_ENGINEERING_GATE') if not pending else 'LABEL_REVIEW_PENDING','pending':sorted(set(pending)),'F':F,'R':R,'N':N,'B':B,'components':{'event':70*F,'negative':20*R*N,'boundary':10*R*B},'details':details,'negative_results':negative}
def read_predictions(reference, root):
    predictions = {}
    for query in reference['queries']:
        identifier = query['query_id']
        duration = query['duration_seconds']
        path = root / identifier / 'events.json'
        prediction = json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(prediction, dict) or prediction.get('query_id') != identifier:
            raise ValueError(f'{identifier}: expected a matching query ID')
        reported = prediction.get('duration_seconds')
        if type(reported) not in (int, float) or not math.isfinite(reported) or abs(round((reported-duration)*1_000_000)) > 50_000:
            raise ValueError(f'{identifier}: invalid reported duration')
        if not isinstance(prediction.get('events'), list):
            raise ValueError(f'{identifier}: expected an events array')
        seen = set()
        for event in prediction['events']:
            if not isinstance(event, dict):
                raise ValueError(f'{identifier}: expected an event object')
            event_id = event.get('event_id')
            if not isinstance(event_id, str) or not event_id or event_id in seen:
                raise ValueError(f'{identifier}: missing or duplicate event ID')
            seen.add(event_id)
            values = [event.get(key) for key in ('start', 'end', 'confidence')]
            if any(type(value) not in (int, float) or not math.isfinite(value) for value in values):
                raise ValueError(f'{identifier}: expected numeric event boundaries and confidence')
            start, end, confidence = values
            if event.get('class') not in CLASSES or not (0 <= start < end and round((end-duration)*1_000_000) <= 20_000 and 0 <= confidence <= 1):
                raise ValueError(f'{identifier}: invalid class, event boundaries or confidence')
        predictions[identifier] = prediction
    return predictions


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', required=True, type=Path)
    parser.add_argument('--predictions', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--engineering-gate', type=Path)
    args = parser.parse_args()
    gate = json.loads(args.engineering_gate.read_text(encoding='utf-8-sig')).get('pass') if args.engineering_gate else None
    if gate is False:
        result = {'formal_total': 0, 'engineering_gate': False, 'status': 'ENGINEERING_FAILED'}
    else:
        reference = json.loads(args.reference.read_text(encoding='utf-8-sig'))
        try:
            predictions = read_predictions(reference, args.predictions)
        except (FileNotFoundError, ValueError) as exc:
            result = {'formal_total': 0, 'engineering_gate': False, 'status': 'INVALID_PREDICTIONS', 'detail': str(exc)}
        else:
            result = score(reference, predictions, require_audit=True, engineering_gate=gate)
            result['review_sha256'] = reference['review_sha256']
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({key: value for key, value in result.items() if key not in {'details', 'negative_results'}}))


if __name__ == '__main__':
    main()

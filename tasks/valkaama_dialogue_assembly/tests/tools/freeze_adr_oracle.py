"""Turn reviewed Valkaama decisions into a separate, auditable scoring reference."""
import argparse, hashlib, json, math
from pathlib import Path

def load(p):return json.loads(p.read_bytes())
def digest(x):return hashlib.sha256(json.dumps(x,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
def freeze(gt,decisions):
    rows=load(gt/'valkaama-draft.json')['items']; saved=load(decisions)
    if saved.get('case')!='05' or saved['source_sha256']!=digest(rows):raise ValueError('Wrong film or stale review batch')
    oracle=load(gt/'oracle.json'); source=load(gt/'review-input.json'); candidates=load(gt/'case-root/private/candidate-source-map.json')['candidates']
    if oracle.get('film')!='Valkaama' or len(rows)!=43:raise ValueError('Unexpected locked cut')
    pending=[r['id'] for r in rows if saved['records'].get(r['id'],{}).get('status')!='confirmed']
    if pending:raise ValueError('Needs confirmation: '+', '.join(pending))
    for r,c,m in zip(rows,oracle['cues'],source['cues'],strict=True):
        k=r['id']; rec=saved['records'][k]; d=rec['decision']; voice=d['spans']; shift=c['source_to_timeline_offset_s']; lo,hi=[t+shift for t in m['reel_source_s']]
        if rec['id']!=k or m['id']!=k or c['id']!=k or d['role'] not in list('ABCDE') or not voice or not all(lo<=a<b<=hi for a,b in voice) or any(x[1]>y[0] for x,y in zip(voice,voice[1:])):raise ValueError('Invalid role or spans: '+k)
        s=max(lo,math.floor(25*min(voice[0][0],m['subtitle_local_s'][0]))/25);e=min(hi,math.ceil(25*max(voice[-1][1],m['subtitle_local_s'][1]))/25)
        ids=[]
        for clip in candidates:
            left=clip['source_start_sample']/48000+shift; right=clip['source_end_sample']/48000+shift
            if sum(max(0,min(b,right)-max(a,left)) for a,b in voice)>=.9*sum(b-a for a,b in voice):ids.append(clip['id'])
        if not ids:raise ValueError('Need a longer candidate: '+k)
        checks=[]
        if len(d['cuts'])!=len(r['reviewCuts']):raise ValueError('Missing cut decision: '+k)
        for n,z in enumerate(d['cuts'],1):
            if z['decision'] in ('outside','no_cut'):continue
            t=z['time']
            if z['decision']!='across' or not any(a<t<b for a,b in voice):raise ValueError('Recheck cut: '+k)
            a,b=next((a,b) for a,b in voice if a<t<b);w=min(.12,t-a,b-t)
            if w<.04:raise ValueError('Less than a frame across cut: '+k)
            checks.append(dict(id=f'{k}-CUT{n}',kind='covered',window_s=[round(t-w,5),round(t+w,5)]))
        for check in r['cuts']:
            a,b=check['window_s']
            if check['kind']=='quiet' and voice[0][0]<a<b<voice[-1][1] and not any(x<b and y>a for x,y in voice):checks.append(check)
        c.update(accepted_roles=[d['role']],start_s=s,duration_s=round(e-s,6),voice_intervals_s=[[round(a-s,6),round(b-s,6)] for a,b in voice],accepted_candidate_ids=ids,continuity_checks=checks,review_sha256=digest(rec))
    if not any(z['kind']=='covered' for c in oracle['cues'] for z in c['continuity_checks']):raise ValueError('No confirmed speech across a picture cut')
    oracle.update(status='frozen',annotation_status='confirmed',review_sha256=digest(saved));return oracle

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('decisions',type=Path);p.add_argument('output',type=Path);args=p.parse_args()
    result=freeze(Path(__file__).resolve().parents[1]/'ground_truth',args.decisions)
    with args.output.open('x',encoding='utf8') as f:json.dump(result,f,indent=2,ensure_ascii=False,allow_nan=False)

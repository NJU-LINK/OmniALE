"""R3 content v2: preserve all weights; require references to support the named relation.

The historical metrics_r3.py and its scores remain archived. No new labels or thresholds
are introduced. This checks the task's existing requirement that references support answers.
"""
import json
from pathlib import Path
import subprocess
import sys
from metrics_r3 import review_score as historical_review_score
from metrics_v2 import validate, ROOT


def review_score(obj, events, mapping):
    legacy = historical_review_score(obj, events, mapping)
    raw_reviews=obj.get('reviews',[]) if isinstance(obj,dict) else []
    if not isinstance(raw_reviews,list): raw_reviews=[]
    reviews = {r['id']:r for r in raw_reviews if isinstance(r,dict) and isinstance(r.get('id'),str)}
    byid = {e['id']:e for e in events}
    for row in legacy['rows']:
        row['historical_pass'] = row['pass']
        row['reference_relation_supported'] = False
        if not row['pass']:
            continue
        r = reviews[row['id']]
        selected = [byid[key] for key in r['event_ids']]
        chosen = r['source_ids']
        supported = (len(chosen) == len(set(chosen)) and set(chosen) == {e['source'] for e in selected})
        cuts = sorted({r['start'],r['end'],
                       *[max(r['start'], min(r['end'],e[k])) for e in selected for k in ('start','end')]})

        def relation(active):
            src = lambda cls: {e['source'] for e in active if e['class']==cls}
            q = row['id']
            if q == 'q1': return bool(src('knock'))
            if q == 'q2': return len(src('speech')) >= 2
            if q == 'q3': return bool(src('door') and src('speech'))
            if q == 'q5': return any(len(src('speech') - {s}) >= 2 for s in src('instrument'))
            if q == 'q6': return any(len(src('speech') - {s}) >= 1 for s in src('footsteps'))
            if q == 'q7': return bool(src('speech') & src('footsteps'))
            if q == 'q8': return bool(src('laughter') and src('speech'))
            if q == 'q9': return bool(src('footsteps'))
            return bool(src('speech'))  # q4/q10 already validate their held-out intervals.

        simultaneous = any(relation([e for e in selected if e['start'] < b and e['end'] > a])
                           for a,b in zip(cuts,cuts[1:]) if b>a)
        row['reference_relation_supported'] = bool(supported and simultaneous)
        row['pass'] = row['pass'] and row['reference_relation_supported']
    legacy['fraction'] = sum(row['pass'] for row in legacy['rows'])/len(legacy['rows'])
    legacy['points'] = legacy['fraction']*10
    legacy['version'] = 'r3-review-references-v2'
    return legacy


if __name__ == '__main__':
    project=Path(sys.argv[1])
    if project.is_dir(): project=project/'events.json'
    result=json.loads(subprocess.check_output([sys.executable,str(Path(__file__).with_name('metrics_r3.py')),str(project)],encoding='utf-8'))
    obj=json.loads(project.read_text(encoding='utf-8'))
    try: reviews=json.loads(project.with_name('reviews.json').read_text(encoding='utf-8'))
    except (FileNotFoundError,ValueError): reviews={}
    try:
        events=validate(obj,json.loads((ROOT/'gt/gold.json').read_text(encoding='utf-8'))['classes'])
    except (ValueError,TypeError,KeyError): events=[]
    semantics=review_score(reviews,events,result['identity']['mapping'])
    result['historical_score']=result['score']
    result['score']+=semantics['points']-result['review_semantics']['points']
    result['review_semantics']=semantics
    result['version']='roomsound-r3-content-audited-v2'
    print(json.dumps(result,ensure_ascii=False,indent=2))

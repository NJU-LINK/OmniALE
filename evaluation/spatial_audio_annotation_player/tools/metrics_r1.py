"""Round 1: performer identity and cross-modal review questions."""
import json
import math
import sys
from pathlib import Path
from collections import Counter
import numpy as np
from scipy.optimize import linear_sum_assignment
from metrics_v2 import score, validate, angle, direction, ROOT

def identity(pr, gt):
 confusion=Counter();ng=npred=0
 for i in range(600):
  t=(i+.5)/10
  g=[e for e in gt if e['start']<=t<e['end']]
  p=[e for e in pr if e['start']<=t<e['end']]
  ng+=len(g);npred+=len(p)
  if not g or not p:continue
  cost=np.full((len(p),len(g)),1000.)
  for a,e in enumerate(p):
   for b,f in enumerate(g):
    if e['class']==f['class']:
     err=angle(direction(e,t),direction(f,t))
     if err<=25:cost[a,b]=err/100
  rows,cols=linear_sum_assignment(cost)
  for a,b in zip(rows,cols):
   if cost[a,b]<1:confusion[p[a]['source'],g[b]['source']]+=1
 ps=sorted({e['source'] for e in pr});gs=sorted({e['source'] for e in gt})
 matrix=np.array([[confusion[p,g] for g in gs] for p in ps])
 mapping={};tp=0
 if matrix.size:
  rows,cols=linear_sum_assignment(-matrix)
  for a,b in zip(rows,cols):
   if matrix[a,b]>0:mapping[ps[a]]=gs[b];tp+=int(matrix[a,b])
 return {'idf1':2*tp/(npred+ng) if npred+ng else 0,'idtp':tp,'predicted_frames':npred,'gold_frames':ng,'mapping':mapping}

QUERIES=[
 ('q1',9.6,10.,{'1','3'},{'laughter'}),
 ('q2',18.1,22.,{'1','3'},{'water','instrument'}),
 ('q3',10.6,17.7,{'2'},{'footsteps','door'}),
 ('q4',45.8,46.4,{'1','3'},{'speech'}),
 ('q5',53.8,54.7,{'3'},{'instrument'}),
 ('q6',23.2,25.9,{'1'},{'speech','water'})]

def review_score(obj,pr,mapping):
 reviews=obj.get('reviews',[]) if isinstance(obj,dict) and obj.get('version')==1 else []
 if not isinstance(reviews,list) or len(reviews)!=6 or len({r.get('id') for r in reviews if isinstance(r,dict) and isinstance(r.get('id'),str)})!=6:reviews=[]
 byid={r.get('id'):r for r in reviews if isinstance(r,dict) and isinstance(r.get('id'),str)}
 byevent={e['id']:e for e in pr};rows=[]
 for key,start,end,sources,classes in QUERIES:
  r=byid.get(key,{})
  try:
   assert not r.get('unresolved',False)
   a,b=r['start'],r['end']
   assert type(a) in (int,float) and type(b) in (int,float) and math.isfinite(a) and math.isfinite(b) and 0<=a<b<=60
   overlap=max(0,min(b,end)-max(a,start));union=max(b,end)-min(a,start)
   temporal=overlap/union>=.5 or (abs(a-start)<=.2 and abs(b-end)<=.2)
   chosen=r['source_ids'];assert isinstance(chosen,list) and all(isinstance(s,str) for s in chosen)
   mapped={mapping.get(s) for s in chosen}
   selected=[byevent[x] for x in r['event_ids']]
   class_ok=classes.issubset({e['class'] for e in selected})
   source_ok=mapped==sources and len(set(chosen))==len(sources)
   evidence_ok=all(e['source'] in chosen and e['start']<b and e['end']>a for e in selected) if key!='q6' else all(e['source'] in chosen for e in selected)
   ok=temporal and source_ok and class_ok and evidence_ok
   rows.append({'id':key,'pass':bool(ok),'time_iou':overlap/union,'temporal':bool(temporal),'source_ok':source_ok,'class_ok':class_ok,'evidence_ok':evidence_ok})
  except (KeyError,TypeError,ValueError,AssertionError,ZeroDivisionError):rows.append({'id':key,'pass':False,'error':'Missing or invalid review fields/references'})
 return {'fraction':sum(r['pass'] for r in rows)/6,'rows':rows}

if __name__=='__main__':
 prfile=Path(sys.argv[1]);gold=json.loads((ROOT/'gt/gold.json').read_text(encoding='utf-8'))
 obj=json.loads(prfile.read_text(encoding='utf-8'));base=score(obj,gold)
 try:pr=validate(obj,gold['classes'])
 except (ValueError,TypeError,KeyError):pr=[]
 ids=identity(pr,gold['events'])
 semantic=15*base.get('temporal',{}).get('macro_f1',0)+15*base.get('joint_location',{}).get('f1',0)+10*base.get('episode_coverage',{}).get('f1',0)+10*ids['idf1']
 try:reviews=json.loads(prfile.with_name('reviews.json').read_text(encoding='utf-8'))
 except (FileNotFoundError,json.JSONDecodeError):reviews={}
 print(json.dumps({'score':semantic,'maximum':50,'base':base,'identity':ids,'review_semantics':review_score(reviews,pr,ids['mapping'])},indent=2))

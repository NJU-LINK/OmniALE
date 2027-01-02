import json,sys,math
from pathlib import Path
import numpy as np
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
def direction(e,t):
 p=e['trajectory'];wrap=lambda x:(x+180)%360-180
 if t<=p[0]['time']:return p[0]
 for a,b in zip(p,p[1:]):
  if t<=b['time']:
   q=(t-a['time'])/(b['time']-a['time']);return {'azimuth':wrap(a['azimuth']+q*wrap(b['azimuth']-a['azimuth'])),'elevation':a['elevation']+q*(b['elevation']-a['elevation'])}
 return p[-1]
def angle(a,b):
 def vec(p):
  az,el=map(math.radians,[p['azimuth'],p['elevation']]);return np.array([math.cos(el)*math.cos(az),math.cos(el)*math.sin(az),math.sin(el)])
 return math.degrees(math.acos(float(np.clip(np.dot(vec(a),vec(b)),-1,1))))
def match(edges,n):
 assigned={}
 def aug(i,seen):
  for j in edges[i]:
   if j in seen:continue
   seen.add(j)
   if j not in assigned or aug(assigned[j],seen):assigned[j]=i;return True
  return False
 return sum(aug(i,set()) for i in range(n))
def f1(tp,fp,fn):return 2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else 1.
def perception(file):
 gold=json.loads((ROOT/'gt/gold.json').read_text());gt=gold['events'];errors=[]
 try:
  obj=json.loads(Path(file).read_text(encoding='utf-8'));pr=obj['events'];assert obj['version']==1 and isinstance(pr,list) and len(pr)<=600
  ids=set()
  for e in pr:
   assert e['id'] not in ids and isinstance(e['id'],str);ids.add(e['id'])
   assert e['class'] in gold['classes'] and isinstance(e['source'],str)
   assert 0<=e['start']<e['end']<=60 and len(e['trajectory'])>=1
   last=-1
   for p in e['trajectory']:
    assert all(isinstance(p[k],(float,int)) and math.isfinite(p[k]) for k in ['time','azimuth','elevation'])
    assert 0<=p['time']<=60 and p['time']>last and -180<=p['azimuth']<=180 and -90<=p['elevation']<=90;last=p['time']
 except Exception as e:return {'score':0,'maximum':50,'error':'Invalid events.json: '+str(e)}
 classes=sorted({e['class'] for e in gt+pr});counts={c:[0,0,0] for c in classes};joint=[0,0,0]
 for i in range(600):
  t=(i+.5)/10;g=[e for e in gt if e['start']<=t<e['end']];p=[e for e in pr if e['start']<=t<e['end']]
  gc={e['class'] for e in g};pc={e['class'] for e in p}
  for c in classes:counts[c][0]+=int(c in gc and c in pc);counts[c][1]+=int(c in pc and c not in gc);counts[c][2]+=int(c in gc and c not in pc)
  edges=[[j for j,b in enumerate(g) if a['class']==b['class'] and angle(direction(a,t),direction(b,t))<=25] for a in p];m=match(edges,len(p));joint[0]+=m;joint[1]+=len(p)-m;joint[2]+=len(g)-m
 per_class={c:{'tp':x[0],'fp':x[1],'fn':x[2],'f1':f1(*x)} for c,x in counts.items()};temporal=sum(x['f1'] for x in per_class.values())/len(classes)
 edges=[]
 for a in pr:
  targets=[]
  for j,b in enumerate(gt):
   intersection=max(0,min(a['end'],b['end'])-max(a['start'],b['start']));union=max(a['end'],b['end'])-min(a['start'],b['start']);t=(max(a['start'],b['start'])+min(a['end'],b['end']))/2
   if a['class']==b['class'] and intersection/union>=.3 and angle(direction(a,t),direction(b,t))<=25:targets.append(j)
  edges.append(targets)
 m=match(edges,len(pr));episode=f1(m,len(pr)-m,len(gt)-m);spatial=f1(*joint)
 return {'score':round(20*temporal+20*spatial+10*episode,4),'maximum':50,'temporal':{'score':20*temporal,'macro_f1':temporal,'per_class':per_class},'joint_location':{'score':20*spatial,'f1':spatial,'tp':joint[0],'fp':joint[1],'fn':joint[2],'angular_tolerance':25},'episodes':{'score':10*episode,'f1':episode,'matched':m,'predicted':len(pr),'gold':len(gt),'iou_threshold':.3},'errors':errors}
def image_metric(a,b):
 x=np.asarray(Image.open(a).convert('RGB'),float);y=np.asarray(Image.open(b).convert('RGB').resize((x.shape[1],x.shape[0])),float);h,w=x.shape[:2];x=x[int(.08*h):int(.92*h),int(.08*w):int(.92*w)];y=y[int(.08*h):int(.92*h),int(.08*w):int(.92*w)];d=np.mean(abs(x-y),axis=2).reshape(-1);d.sort();return {'trimmed_mae':float(d[:int(len(d)*.8)].mean()),'image_std':float(x.std())}
if __name__=='__main__':
 if sys.argv[1]=='perception':print(json.dumps(perception(sys.argv[2]),indent=2))
 elif sys.argv[1]=='image':print(json.dumps(image_metric(sys.argv[2],sys.argv[3])))

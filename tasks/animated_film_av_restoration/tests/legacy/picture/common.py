from media import *
import jsonschema,math,wave,os
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def safe(root,name):
 if not isinstance(name,str) or Path(name).is_absolute() or ':' in name or '..' in Path(name).parts:raise ValueError('invalid relative path')
 p=(root/name).resolve();p.relative_to(root.resolve());cur=root
 for bit in Path(name).parts:
  cur=cur/bit
  if cur.is_symlink() or (hasattr(cur,'is_junction') and cur.is_junction()):raise ValueError('links are not submission files')
 if not p.is_file():raise ValueError('missing file: '+name)
 return p
def binding(files):return {k:sha(v) for k,v in files.items()}
def qlow(x,good,bad):return float(np.clip((bad-x)/(bad-good),0,1))
def qhigh(x,bad,good):return float(np.clip((x-bad)/(good-bad),0,1))
def info(path):
 d=probe(path);v=next(s for s in d['streams'] if s['codec_type']=='video');fps=eval_rate(v['avg_frame_rate']);n=sum(1 for _ in frames(path))
 return {'width':v['width'],'height':v['height'],'fps':fps,'frames':n,'seconds':n/fps,'codec':v['codec_name'],'audio':[s for s in d['streams'] if s['codec_type']=='audio']}
def eval_rate(s):a,b=s.split('/');return float(a)/float(b)
def audio(path,sr=8000):return np.frombuffer(subprocess.check_output(['ffmpeg','-v','error','-i',str(path),'-vn','-f','f32le','-ac','1','-ar',str(sr),'-']),'<f4').copy()
def corr(a,b):
 a=np.asarray(a,dtype=float).ravel();b=np.asarray(b,dtype=float).ravel()
 if len(a)!=len(b) or min(np.std(a),np.std(b))<1e-6:return 0.
 return float(np.corrcoef(a,b)[0,1])
def picture_corr(a,b):
 return corr(cv2.resize(cv2.cvtColor(a,cv2.COLOR_BGR2GRAY),(80,48)),cv2.resize(cv2.cvtColor(b,cv2.COLOR_BGR2GRAY),(80,48)))
def crop_at(keys,frame):
 if frame<=keys[0]['frame']:return keys[0]['rect']
 for a,b in zip(keys,keys[1:]):
  if frame<=b['frame']:
   z=(frame-a['frame'])/(b['frame']-a['frame']);return [(1-z)*x+z*y for x,y in zip(a['rect'],b['rect'])]
 return keys[-1]['rect']
def crop_image(im,rect):
 h,w=im.shape[:2];x,y,rw,rh=rect;x0=int(round(x*w));y0=int(round(y*h));x1=int(round((x+rw)*w));y1=int(round((y+rh)*h));return im[max(0,y0):min(h,y1),max(0,x0):min(w,x1)]
def finish(C,files,scores,metrics,hard,environment,out,judge=None):
 rules=read(C/'candidate/public_rules.json');bind=binding(files) if files else {};jr=read(judge) if judge else {};valid=jr.get('binding')==bind and bool(bind) and jr.get('case_id')==C.name[-2:] and jr.get('rubric_sha256')==sha(C/'candidate/public_rules.json')
 pending=[];jscores={};critical=[]
 for it in rules['judge_items']:
  v=jr.get('items',{}).get(it['id'],{}) if valid else {};r=v.get('rating')
  if type(r) not in [int,float] or r not in [0,.5,1] or not v.get('verified') or not v.get('evidence'):pending.append(it['id']);continue
  jscores[it['id']]=it['weight']*r
  if it['critical'] and r==0:critical.append(it['id'])
 uncomputed=[k for k in rules['automatic_weights'] if k not in scores] if environment else []
 subtotal=round(sum(scores.values())+sum(jscores.values()),4);total=None if pending or environment else subtotal
 result={'version':'2.0','case_id':C.name[-2:],'binding':bind,'rubric_sha256':sha(C/'candidate/public_rules.json'),'automatic_scores':scores,'judge_scores':jscores,'metrics':metrics,'hard_failures':sorted(set(hard)),'critical_failures':critical,'environment_errors':environment,'pending_automatic':uncomputed,'pending_judge':pending,'pending_points':sum(x['weight'] for x in rules['judge_items'] if x['id'] in pending)+sum(rules['automatic_weights'][k] for k in uncomputed),'verified_subtotal':subtotal,'formal_total':total,'accepted':False if hard or critical else (None if total is None else total>=80)}
 write(out,result);return result

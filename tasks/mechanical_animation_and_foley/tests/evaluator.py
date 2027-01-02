#!/usr/bin/env python3
"""OmniALE continuous evaluator. Pass policy intentionally undefined."""
from pathlib import Path
import argparse,json,math,os,shutil,subprocess,sys,tempfile,time,traceback
import numpy as np
from PIL import Image
os.environ['PYTHONDONTWRITEBYTECODE']='1'
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).parent/'runtime'))
import adapter
import audio_score
import sfx_score
os.environ['PYTHONDONTWRITEBYTECODE']='1'
sys.dont_write_bytecode=True
Q=Path(__file__).resolve().parent.parent
REQUIRED=['src/index.tsx','src/Replica.tsx','package.json','package-lock.json','PROJECT.md','audio/events.json','audio/render.py','audio/impacts.wav','audio/motion.wav','audio/ambience.wav','audio/mix.wav','output.mp4']
class Invalid(Exception):pass

NONBLANK_SAMPLE_FRAMES=(0,149,299)
AUDIO_FILES=[name for name in REQUIRED if name.startswith('audio/')]
VISUAL_FILES=['src/index.tsx','src/Replica.tsx','package.json','package-lock.json']

def require_files(source,names,gate,label):
 missing=[name for name in names if not (source/name).is_file()]
 gate(label,not missing,missing)

def score_audio(stage,media,c,work,out,gate):
 return sfx_score.score_audio(stage,media,c,work,out,gate,Q,AUDIO_FILES)

def score_visual(stage,media,c,work,out,gate):
 require_files(stage,VISUAL_FILES,gate,'visual_required_deliverables')
 v=[stream for stream in media['streams'] if stream['codec_type']=='video']
 try:frame_count=int(v[0].get('nb_frames',0));duration=float(v[0].get('duration',0))
 except (IndexError,TypeError,ValueError):raise Invalid('video stream lacks readable frame count or duration')
 gate('video_spec',len(v)==1 and v[0].get('codec_name')=='h264' and v[0].get('width')==1920 and v[0].get('height')==1080 and v[0].get('r_frame_rate')=='30/1' and frame_count==300 and abs(duration-10)<.05,{'streams':v})
 visual_logs,vr=adapter.visual(c,stage,work/'visual')
 shutil.copytree(visual_logs,out.parent/'visual-native',dirs_exist_ok=True)
 native=json.loads((visual_logs/'status.json').read_text())
 if native['status']=='evaluation_error':raise RuntimeError(native.get('reason') or native.get('error'))
 gate('visual_native_valid',native['status']=='valid',native.get('error'))
 raw=json.loads((visual_logs/'scores.json').read_text());present=sum(v.get('status')=='present' for v in raw.get('object_gates',{}).values());gate('visible_annotated_objects',present>0,{'present_objects':present})
 return native['score_100'],vr

def run(args):
 start=time.time();out=Path(args.output).resolve();source=Path(args.submission).resolve()
 if out==source or source in out.parents:raise ValueError('Evaluator output must be outside submission directory')
 out.parent.mkdir(parents=True,exist_ok=True)
 result={'schema_version':'omniale-eval-1','task_id':'mechanical_animation_and_foley','task_revision':'3.1.4-no-rgb-gate','aggregation_revision':'visual85-sfx15-lagoon-v314','status':'infrastructure_error','score':None,'score_100':None,'passed':None,'pass_policy':'not_defined_per_specification','hard_gates':{},'components':{},'replay_backend':'docker-swiftshader'}
 gates=result['hard_gates'];source=Path(args.submission).resolve();work=None
 def gate(name,passed,evidence):
  gates[name]={'passed':bool(passed),'evidence':evidence}
  if not passed:raise Invalid(name+': '+str(evidence))
 try:
  gate('submission_directory',source.is_dir(),'Submission directory required')
  # Freeze one copy for both components and media checks.
  files=list(source.rglob('*'));gate('no_symlinks',not any(f.is_symlink() for f in files),'Submission symlinks prohibited')
  gate('regular_files',all(f.is_file() or f.is_dir() for f in files),'Special files prohibited')
  gate('size_limit',sum(f.stat().st_size for f in files if f.is_file() and f.relative_to(source).parts[0] in ['src','public'])<=512*1024**2,'Source and runtime assets <=512 MiB')
  require_files(source,['PROJECT.md','output.mp4'],gate,'required_deliverables')
  work=Path(tempfile.mkdtemp(prefix='sightline-'))
  stage=work/'submission';shutil.copytree(source,stage,symlinks=True)
  result['submission_sha256']=adapter.seal(stage)
  for item in json.loads((Q/'organizer/materials.lock.json').read_text())['files']:
   path=Q/item['package_path']
   if path.is_symlink() or adapter.digest(path)!=item['sha256']:raise RuntimeError('Material mismatch: '+item['package_path'])
  for key,record in json.loads((Q/'tests/GT_FREEZE.json').read_text())['files'].items():
   if adapter.digest(Q/key)!=record['sha256']:raise RuntimeError('Ground truth mismatch: '+key)
  p=subprocess.run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(stage/'output.mp4')],capture_output=True,text=True,timeout=30)
  gate('parse_video',p.returncode==0,p.stderr[-300:]);media=json.loads(p.stdout);v=[x for x in media['streams'] if x['codec_type']=='video']
  gate('video_stream_present',bool(v),'No delivered video')
  frames=NONBLANK_SAMPLE_FRAMES
  extract=work/'delivered';extract.mkdir()
  selector='+'.join('eq(n\\,%s)'%f for f in frames)
  r=subprocess.run(['ffmpeg','-v','error','-i',str(stage/'output.mp4'),'-vf','select='+selector,'-vsync','0',str(extract/'%03d.png')],capture_output=True,text=True,timeout=60)
  images=sorted(extract.glob('*.png'))
  gate('decode_frames',r.returncode==0 and bool(images),r.stderr[-300:])
  pixels=[np.asarray(Image.open(image).convert('RGB'),dtype=float)/255 for image in images]
  variances=[float((x@[.299,.587,.114]).std()) for x in pixels];gate('visual_nonblank',max(variances)>1/255,{'sample_std':variances,'minimum':1/255})
  c=adapter.config()
  preflight=adapter.preflight(c)
  (out.parent/'runtime-preflight.json').write_text(json.dumps(preflight,indent=2))
  if preflight['returncode']!=0 or 'runtime_ready' not in preflight['stdout']:raise RuntimeError('Sandbox preflight failed: '+str(preflight))
  components={}
  visual_receipt=None
  for name,weight in [('audio',.15),('visual',.85)]:
   try:
    if name=='audio':
     detail=score_audio(stage,media,c,work,out,gate)
     components[name]={'score':detail['score_100'],'weight':weight,'status':detail['status']}
     continue
    else:
     value,visual_receipt=score_visual(stage,media,c,work,out,gate)
    components[name]={'score':value,'weight':weight,'status':'valid'}
   except (Invalid,audio_score.Invalid) as exc:
    components[name]={'score':0.0,'weight':weight,'status':'invalid_submission','reason':str(exc)}
  for name,item in components.items():
   value=item['score']
   if value is not None and (isinstance(value,(bool,np.bool_)) or not isinstance(value,(float,int,np.floating,np.integer)) or not math.isfinite(value) or not 0<=value<=100+1e-8):
    raise RuntimeError('Unexpected component score: '+name)
   if value is not None:item['score']=min(100.,float(value))
   if item.get('status') not in ('valid','invalid_submission'):
    raise RuntimeError('Incomplete component: '+name)
  total=None if any(item['score'] is None for item in components.values()) else sum(item['score']*item['weight'] for item in components.values())
  status='infrastructure_error' if total is None else 'evaluated' if any(item['status']=='valid' for item in components.values()) else 'hard_gate_failed'
  evidence={key:file for key,file in [('audio_result','audio-result.json'),('audio_replay','audio-replay.json'),('visual_native','visual-native/')] if (out.parent/file).exists()}
  result['evidence_sha256']={name:adapter.seal(out.parent/file) if (out.parent/file).is_dir() else adapter.digest(out.parent/file) for name,file in evidence.items()}
  result.update(status=status,score=total,score_100=total,components=components,runtime={'mode':c.get('mode'),'visual_receipt':visual_receipt,'docker_image':c['image']},evidence=evidence)
 except (Invalid,audio_score.Invalid) as e:result.update(status='hard_gate_failed',score=0.0,score_100=0.0,reason=str(e))
 except BaseException as e:result.update(status='infrastructure_error',score=None,score_100=None,reason=type(e).__name__+': '+str(e));result['traceback']=traceback.format_exc()[-5000:]
 finally:
  if work:
   try:
    if 'submission_sha256' in result and adapter.seal(source)!=result['submission_sha256']:raise RuntimeError('Submission changed during evaluation')
   except Exception as exc:result.update(status='infrastructure_error',score=None,score_100=None,reason=str(exc))
   shutil.rmtree(work,ignore_errors=True)
 result['seconds']=time.time()-start
 try:payload=json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)
 except (TypeError,ValueError,OverflowError):
  result=dict(task_id=Q.name,status='infrastructure_error',reason='Non-finite or invalid host measurements',
              score=None,score_100=None,passed=None,pass_policy='not_defined_per_specification')
  payload=json.dumps(result)
 out.write_text(payload+'\n',encoding='utf-8')
 print(json.dumps({k:result[k] for k in ['status','score','passed','pass_policy']}))
 return 2 if result['status']=='infrastructure_error' else 0
def main():
 p=argparse.ArgumentParser();p.add_argument('submission');p.add_argument('--output',required=True);a=p.parse_args()
 if Path(a.output).resolve()==Path(a.submission).resolve() or Path(a.submission).resolve() in Path(a.output).resolve().parents:p.error('Evaluator output must be outside submission directory')
 destination=Path(a.output).resolve()
 if destination.exists() or any((destination.parent/name).exists() for name in ('runtime-preflight.json','visual-native','audio-result.json','audio-replay.json')):
  p.error('Use a fresh output path and evidence directory for each attempt')
 return run(a)

if __name__=='__main__':
 raise SystemExit(main())

from restore26 import *
from spring_quality import PictureMeasurements

BLOCKS=[(48,144),(144,264),(288,432),(432,600)]
EVENTS=[(96,240),(408,504)]

def light_measure(base,target,output):
 b,t,y=[lin(x.astype(np.float32)/255) for x in (base,target,output)]
 d=t-b
 tiles=[float(np.abs((y-t)[a:c,e:f].mean(axis=(0,1))).mean()) for a,c in zip(np.linspace(0,H,4,dtype=int)[:-1],np.linspace(0,H,4,dtype=int)[1:]) for e,f in zip(np.linspace(0,W,5,dtype=int)[:-1],np.linspace(0,W,5,dtype=int)[1:])]
 return float(np.sum((y-b)*d)),float(np.sum(d*d)),max(tiles)

def evaluate_picture(C,submission):
 C=Path(C);submission=Path(submission);files={};scores={};metrics={};hard=[];environment=[];truth=C/'tests/ground_truth/restoration'; materials=C/'environment/materials'
 def gate(test,name):
  if not test:hard.append(name)
 try:
  manifest=read(submission/'submission.json');jsonschema.validate(manifest,read(materials/'output_schema.json'));files={k:safe(submission,v) for k,v in manifest['files'].items()}
  project=read(files['project']);jsonschema.validate(project,read(materials/'project_schema.json'));jsonschema.validate(read(files['report']),read(materials/'report_schema.json'))
  gate(project['frame_map']==list(range(N)),'frame_map_not_identity')
  for name in ['master','repair','preview']:
   media=probe(files[name]);streams=[s for s in media['streams'] if s['codec_type']=='video'];v=streams[0];d={'width':v['width'],'height':v['height'],'fps':eval_rate(v['avg_frame_rate']),'codec':v['codec_name'],'audio':[s for s in media['streams'] if s['codec_type']=='audio']};metrics[name]=d
   # Actual frame counts are verified by the synchronized full decode below,
   # rather than decoding three complete files twice or trusting metadata.
   good=len(streams)==1 and (d['width'],d['height'])==(W,H) and abs(d['fps']-FPS)<.001 and not d['audio']
   good=good and (d['codec']=='h264' and files[name].suffix.lower()=='.mp4' if name=='preview' else d['codec']=='ffv1' and files[name].suffix.lower()=='.mkv' and v['pix_fmt'] in ['bgr0','bgra','rgb24','bgr24','gbrp'])
   gate(good,name+'_format')
  if hard:raise ValueError('format/project gate; pixel comparison aborted')
  with np.load(truth/'motion.npz') as data:
   flows=data['flow'];valid=np.unpackbits(data['valid'],axis=2)[:,:,:W//2].astype(bool);motion=np.unpackbits(data['motion'],axis=2)[:,:,:W].astype(bool)
  paths=[files['master'],files['repair'],files['preview'],materials/'input/damaged.mkv',truth/'target.mkv',truth/'display_base.mkv']
  block=np.zeros((4,3));lights=np.zeros((2,3));move_sum=move_count=edge_diff=edge_sum=edge_candidate=0.;temporal=[];protection=[];preview_err=[];preview_corr=[];replay_max=mid_max=zero_max=changed=0;frozen=longest=0;prev_y=prev_t=None
  gridx,gridy=np.meshgrid(np.arange(W//2,dtype=np.float32),np.arange(H//2,dtype=np.float32))
  count=0;quality=PictureMeasurements(read(truth/'shot_cuts.json')['cuts'])
  for n,row in enumerate(zip_longest(*(frames(p) for p in paths))):
   if any(x is None for x in row):raise ValueError('unequal decoded frame counts')
   if n>=N:raise ValueError('too many decoded frames')
   y,r,p,x,t,b=row;count+=1
   replay_max=max(replay_max,int(np.abs(rebuild(x,r).astype(np.int16)-y).max()))
   zero_max=max(zero_max,int(np.abs(rebuild(x,r,0).astype(np.int16)-x).max()))
   mid_max=max(mid_max,float(np.abs(rebuild(x,r,.5).astype(np.float32)-(x.astype(np.float32)+y)/2).max()))
   changed+=int(np.count_nonzero(r!=128))
   preview_err.append(float(np.abs(p.astype(np.float32)-y).mean()/255));preview_corr.append(picture_corr(p,y))
   yf=y.astype(np.float32)/255;tf=t.astype(np.float32)/255;xf=x.astype(np.float32)/255
   if protected(n):protection.append(float(np.abs(yf-xf).mean()))
   else:
    for j,(a,c) in enumerate(BLOCKS):
     if a<=n<c:block[j]+=[float(np.mean((xf-tf)**2)),float(np.mean((yf-tf)**2)),1]
    mask=motion[n];move_sum+=float(np.abs(yf-tf)[mask].sum());move_count+=int(mask.sum())*3
    gt=gradient(t);gy=gradient(y);edges=gt>.08
    edge_sum+=float(gt[edges].sum());edge_candidate+=float(gy[edges].sum());edge_diff+=float(np.abs(gy-gt)[edges].sum())
   projection=None
   for j,(a,c) in enumerate(EVENTS):
    if a<=n<c:
     num,den,err=light_measure(b,t,y);lights[j,0]+=num;lights[j,1]+=den;lights[j,2]=max(lights[j,2],err)
     projection=(num,den)
   quality.frame(n,y,t,motion[n],gy if not protected(n) else None,gt if not protected(n) else None,projection)
   small_y=cv2.resize(cv2.cvtColor(y,cv2.COLOR_BGR2GRAY),(W//2,H//2)).astype(np.float32)/255
   small_t=cv2.resize(cv2.cvtColor(t,cv2.COLOR_BGR2GRAY),(W//2,H//2)).astype(np.float32)/255
   if n:
    if not protected(n) and not protected(n-1):
     f=flows[n-1].astype(np.float32);mx=gridx+f[:,:,0];my=gridy+f[:,:,1]
     residual=(small_y-cv2.remap(prev_y,mx,my,cv2.INTER_LINEAR))-(small_t-cv2.remap(prev_t,mx,my,cv2.INTER_LINEAR))
     if valid[n-1].any():temporal.append(float(np.abs(residual)[valid[n-1]].mean()))
    stalled=float(np.abs(small_y-prev_y).mean())<.0001 and float(np.abs(small_t-prev_t).mean())>.003
    frozen=frozen+1 if stalled else 0;longest=max(longest,frozen)
   prev_y=small_y;prev_t=small_t
  gate(count==N,'decoded_frame_count');gate(replay_max<=1 and zero_max==0 and mid_max<=1,'repair_reconstruction');gate(changed>0,'empty_repair')
  gate(max(preview_err)<=.025 and min(preview_corr)>=.97,'preview_not_master')
  gains=10*np.log10(np.maximum(block[:,0],1e-12)/np.maximum(block[:,1],1e-12));motion_mae=move_sum/max(move_count,1);grad_err=edge_diff/max(edge_sum,1e-12);grad_ratio=edge_candidate/max(edge_sum,1e-12);temp=float(np.mean(temporal));protect=max(protection);light_gain=lights[:,0]/np.maximum(lights[:,1],1e-12);light_err=float(lights[:,2].max())

  metrics.update({'frames_checked':count,'repair':{'maximum_sample_error':replay_max,'strength0_max_error':zero_max,'strength_half_max_midpoint_error':mid_max,'changed_channel_samples':changed},'preview':{'maximum_frame_mae':max(preview_err),'minimum_frame_correlation':min(preview_corr)},'block_psnr_gain_db':gains.tolist(),'motion_mae':motion_mae,'gradient_relative_error':grad_err,'gradient_ratio':grad_ratio,'temporal_residual':temp,'maximum_frozen_run':longest,'protected_maximum_frame_mae':protect,'intent_projection_gains':light_gain.tolist(),'light_maximum_frame_tile_mae':light_err})
  scores={'delivery':5.,'repair_replay':5. if 'repair_reconstruction' not in hard and changed>0 else 0.,'restoration':15*float(np.mean([qhigh(g,0,5) for g in gains])),'motion_detail':7.5*(qlow(motion_mae,.012,.060)+qlow(grad_err,.10,.70)),'temporal':5*qlow(temp,.006,.035),'lighting':10*qlow(light_err,.003,.025),'protected':5*qlow(protect,.001,.006)}
  metrics['restoration_quality_l1']=quality.report()
  if 'preview_not_master' in hard:scores['delivery']=0.
 except FileNotFoundError as e:environment.append('missing_runtime_or_truth:'+str(e))
 except Exception as e:hard.append('invalid_submission:'+str(e))
 return dict(automatic_scores=scores,metrics=metrics,hard_failures=hard,environment_errors=environment)

from restore26 import *
from restoration_quality import PictureMeasurements

BLOCKS=[(48,144),(144,264),(288,432),(432,600)]
EVENTS=[(96,240),(408,504)]

def light_measure(base,target,output):
 b,t,y=[lin(x.astype(np.float32)/255) for x in (base,target,output)]
 d=t-b
 tiles=[float(np.abs((y-t)[a:c,e:f].mean(axis=(0,1))).mean()) for a,c in zip(np.linspace(0,H,4,dtype=int)[:-1],np.linspace(0,H,4,dtype=int)[1:]) for e,f in zip(np.linspace(0,W,5,dtype=int)[:-1],np.linspace(0,W,5,dtype=int)[1:])]
 return float(np.sum((y-b)*d)),float(np.sum(d*d)),max(tiles)

def canny_edge_iou(output_gray, target_gray, thresholds, empty_union):
  output_edges = cv2.Canny(output_gray, *thresholds) > 0
  target_edges = cv2.Canny(target_gray, *thresholds) > 0
  union = np.count_nonzero(output_edges | target_edges)
  if union == 0:
    return empty_union
  return np.count_nonzero(output_edges & target_edges) / union

def evaluate_picture(C,submission):
 C=Path(C);submission=Path(submission);files={};scores={};metrics={};hard=[];environment=[];truth=C/'tests/ground_truth/restoration'; materials=C/'environment/materials'
 def gate(test,name):
  if not test:hard.append(name)
 try:
  manifest=read(submission/'submission.json');jsonschema.validate(manifest,read(materials/'output_schema.json'));files={k:safe(submission,v) for k,v in manifest['files'].items() if k not in ('preview','av_preview')}
  project=read(files['project']);jsonschema.validate(project,read(materials/'project_schema.json'));jsonschema.validate(read(files['report']),read(materials/'report_schema.json'))
  gate(project['frame_map']==list(range(N)),'frame_map_not_identity')
  for name in ['master','repair']:
   media=probe(files[name]);streams=[s for s in media['streams'] if s['codec_type']=='video'];v=streams[0];d={'width':v['width'],'height':v['height'],'fps':eval_rate(v['avg_frame_rate']),'codec':v['codec_name'],'audio':[s for s in media['streams'] if s['codec_type']=='audio']};metrics[name]=d
   # Actual frame counts are verified by the synchronized full decode below,
   # rather than decoding both complete files twice or trusting metadata.
   good=len(streams)==1 and (d['width'],d['height'])==(W,H) and abs(d['fps']-FPS)<.001 and not d['audio']
   good=good and (d['codec']=='ffv1' and files[name].suffix.lower()=='.mkv' and v['pix_fmt'] in ['bgr0','bgra','rgb24','bgr24','gbrp'])
   gate(good,name+'_format')
  if hard:raise ValueError('format/project gate; pixel comparison aborted')
  with np.load(truth/'motion_regenerated.npz') as data:
   flows=data['flow'];valid=np.unpackbits(data['valid'],axis=2)[:,:,:W//2].astype(bool);motion=np.unpackbits(data['motion'],axis=2)[:,:,:W].astype(bool)
  paths=[files['master'],files['repair'],materials/'input/damaged.mkv',truth/'target.mkv',truth/'display_rgb8.mkv']
  block=np.zeros((4,3));lights=np.zeros((2,3));move_sum=move_count=edge_diff=edge_sum=edge_candidate=0.;temporal=[];protection=[];replay_max=mid_max=zero_max=changed=0;frozen=longest=0;prev_y=prev_t=None
  gridx,gridy=np.meshgrid(np.arange(W//2,dtype=np.float32),np.arange(H//2,dtype=np.float32))
  count=0;quality=PictureMeasurements()
  canny = read(C/'tests/legacy_rubric.json')['layers']['L1']['picture_canny_iou']
  x1, y1, x2, y2 = canny['roi_xyxy_half_open']
  roi = np.s_[y1:y2, x1:x2]
  full_ious, roi_ious = [], []
  for n,row in enumerate(zip_longest(*(frames(p) for p in paths))):
   if any(x is None for x in row):raise ValueError('unequal decoded frame counts')
   if n>=N:raise ValueError('too many decoded frames')
   y,r,x,t,b=row;count+=1
   replay_max=max(replay_max,int(np.abs(rebuild(x,r).astype(np.int16)-y).max()))
   zero_max=max(zero_max,int(np.abs(rebuild(x,r,0).astype(np.int16)-x).max()))
   # Diagnostic only. Clipping after adding the correction need not commute with averaging.
   mid_max=max(mid_max,float(np.abs(rebuild(x,r,.5).astype(np.float32)-(x.astype(np.float32)+y)/2).max()))
   changed+=int(np.count_nonzero(r!=128))
   yf=y.astype(np.float32)/255;tf=t.astype(np.float32)/255;xf=x.astype(np.float32)/255
   if protected(n):protection.append(float(np.abs(yf-xf).mean()))
   else:
    for j,(a,c) in enumerate(BLOCKS):
     if a<=n<c:block[j]+=[float(np.mean((xf-tf)**2)),float(np.mean((yf-tf)**2)),1]
    mask=motion[n];move_sum+=float(np.abs(yf-tf)[mask].sum());move_count+=int(mask.sum())*3
    gt=gradient(t);gy=gradient(y);edges=gt>.08
    edge_sum+=float(gt[edges].sum());edge_candidate+=float(gy[edges].sum());edge_diff+=float(np.abs(gy-gt)[edges].sum())
   light_projection=None
   for j,(a,c) in enumerate(EVENTS):
    if a<=n<c:
     num,den,err=light_measure(b,t,y);lights[j,0]+=num;lights[j,1]+=den;lights[j,2]=max(lights[j,2],err)
     light_projection=(num,den)
   quality.frame(n,y,t,motion[n],gy if not protected(n) else None,gt if not protected(n) else None,light_projection)
   output_gray = cv2.cvtColor(y, cv2.COLOR_BGR2GRAY)
   target_gray = cv2.cvtColor(t, cv2.COLOR_BGR2GRAY)
   thresholds = canny['canny_thresholds']
   empty_union = canny['empty_union_iou']
   full_ious.append(canny_edge_iou(output_gray, target_gray, thresholds, empty_union))
   roi_ious.append(canny_edge_iou(output_gray[roi], target_gray[roi], thresholds, empty_union))
   small_y=cv2.resize(output_gray,(W//2,H//2)).astype(np.float32)/255
   small_t=cv2.resize(target_gray,(W//2,H//2)).astype(np.float32)/255
   if n:
    if not protected(n) and not protected(n-1):
     f=flows[n-1].astype(np.float32);mx=gridx+f[:,:,0];my=gridy+f[:,:,1]
     residual=(small_y-cv2.remap(prev_y,mx,my,cv2.INTER_LINEAR))-(small_t-cv2.remap(prev_t,mx,my,cv2.INTER_LINEAR))
     if valid[n-1].any():temporal.append(float(np.abs(residual)[valid[n-1]].mean()))
    stalled=float(np.abs(small_y-prev_y).mean())<.0001 and float(np.abs(small_t-prev_t).mean())>.003
    frozen=frozen+1 if stalled else 0;longest=max(longest,frozen)
   prev_y=small_y;prev_t=small_t
  gate(count==N,'decoded_frame_count');gate(replay_max<=1 and zero_max==0,'repair_reconstruction');gate(changed>0,'empty_repair')
  gains=10*np.log10(np.maximum(block[:,0],1e-12)/np.maximum(block[:,1],1e-12));motion_mae=move_sum/max(move_count,1);grad_err=edge_diff/max(edge_sum,1e-12);grad_ratio=edge_candidate/max(edge_sum,1e-12);temp=float(np.mean(temporal));protect=max(protection);light_gain=lights[:,0]/np.maximum(lights[:,1],1e-12);light_err=float(lights[:,2].max())

  metrics.update({'frames_checked':count,'repair':{'maximum_sample_error':replay_max,'strength0_max_error':zero_max,'strength_half_max_midpoint_error':mid_max,'changed_channel_samples':changed},'block_psnr_gain_db':gains.tolist(),'motion_mae':motion_mae,'gradient_relative_error':grad_err,'gradient_ratio':grad_ratio,'temporal_residual':temp,'maximum_frozen_run':longest,'protected_maximum_frame_mae':protect,'intent_projection_gains':light_gain.tolist(),'light_maximum_frame_tile_mae':light_err})
  from restoration_weighting import picture_points
  metrics['restoration_quality_l1']=quality.report()
  scores=picture_points('05', metrics)
  if count == canny['frame_count']:
    full_weight = canny['full_frame_weight']
    roi_weight = canny['roi_weight']
    mean_full = float(np.mean(full_ious))
    mean_roi = float(np.mean(roi_ious))
    mean_weighted = float(np.mean(full_weight * np.asarray(full_ious) + roi_weight * np.asarray(roi_ious)))
    metrics['canny_edge_iou'] = {
      'frame_count': count, 'thresholds': thresholds, 'roi_xyxy_half_open': canny['roi_xyxy_half_open'],
      'mean_full_frame_iou': mean_full, 'mean_roi_iou': mean_roi, 'mean_weighted_iou': mean_weighted,
    }
 except FileNotFoundError as e:environment.append('missing_runtime_or_truth:'+str(e))
 except (ValueError,IndexError,KeyError,ZeroDivisionError,jsonschema.ValidationError,subprocess.CalledProcessError) as e:hard.append('invalid_submission:'+str(e))
 return dict(automatic_scores=scores,metrics=metrics,hard_failures=hard,environment_errors=environment)

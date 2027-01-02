"""Measure actual delivered video appearance and native-scene alpha silhouettes."""
import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import subprocess
import sys

p=argparse.ArgumentParser()
p.add_argument('--reference-root',required=True,type=Path)
p.add_argument('--evaluation',required=True,type=Path)
p.add_argument('--submission',type=Path)
p.add_argument('--ffmpeg-dir',required=True,type=Path)
p.add_argument('--metrics-runtime',type=Path)
p.add_argument('--self-control',action='store_true')
args=p.parse_args()
if args.metrics_runtime:sys.path.insert(0,str(args.metrics_runtime))
import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity
reference_root=args.reference_root;evaluation=args.evaluation
if not args.self_control and args.submission is None:p.error('--submission is required')
delivery=args.submission
out=evaluation/'self-image-control' if args.self_control else evaluation
out.mkdir(parents=True,exist_ok=True)
protocol=json.loads((evaluation/'PROTOCOL.json').read_text(encoding='utf-8'))
ffmpeg=args.ffmpeg_dir/'ffmpeg.exe';ffprobe=args.ffmpeg_dir/'ffprobe.exe'
if not ffmpeg.exists():ffmpeg=args.ffmpeg_dir/'ffmpeg';ffprobe=args.ffmpeg_dir/'ffprobe'
if args.self_control:raise ValueError('Self-control uses the separate validation fixture')
video=delivery/'T1.mp4'
decoded=out/'decoded-video';decoded.mkdir(exist_ok=True)
probe=json.loads(subprocess.check_output([str(ffprobe),'-v','error','-count_frames','-show_streams','-show_format','-of','json',video.name],cwd=video.parent))
vs=next(s for s in probe['streams'] if s['codec_type']=='video')
assert (vs['width'],vs['height'])==(1280,720)
assert int(vs['nb_read_frames'])==protocol['frame_count']
assert vs['r_frame_rate']=='30/1' and vs['avg_frame_rate']=='30/1'
assert abs(float(vs['duration'])-protocol['duration_s'])<1/30
with (out/'video-decode.log').open('w') as log:
    subprocess.run([str(ffmpeg),'-y','-hide_banner','-i',str(video),'-map','0:v:0','-fps_mode','passthrough','-start_number','0',str(decoded/'%04d.png')],stdout=log,stderr=log,check=True)
bg=np.asarray([32,38,48],dtype=np.float32)/255
def load(path):return np.asarray(Image.open(path).convert('RGBA'),dtype=np.float32)/255
def compose(a):return a[:,:,:3]*a[:,:,3:4]+bg*(1-a[:,:,3:4])
def metrics(r,s,mask):
    _,ssim=structural_similarity(r,s,data_range=1,channel_axis=2,gaussian_weights=True,sigma=1.5,use_sample_covariance=False,full=True)
    return {'SSIM':float(ssim.mean(axis=2)[mask].mean()),'pixels':int(mask.sum())}


def comparison_card(left, right, path):
    path.parent.mkdir(exist_ok=True)
    card = Image.new('RGB', (1280 * 2, 720))
    for x, frame in ((0, left), (1280, right)):
        image = Image.fromarray(np.uint8(np.clip(frame * 255, 0, 255)))
        card.paste(image, (x, 0))
    card.save(path, quality=95)


replay = evaluation / 'candidate' / 'replay'
replay_report = {
    'scene_sha256': hashlib.sha256((delivery / 'scene.blend').read_bytes()).hexdigest(),
    'T1_sha256': hashlib.sha256(video.read_bytes()).hexdigest(),
    'protocol_sha256': hashlib.sha256((evaluation / 'PROTOCOL.json').read_bytes()).hexdigest(),
    'frames': {},
}
result={'frames':{},'versions':{n:importlib.metadata.version(n) for n in ['numpy','Pillow','scikit-image']},'video':{'frames':int(vs['nb_read_frames']),'fps':vs['avg_frame_rate'],'duration':probe['format']['duration'],'audio_streams':sum(s['codec_type']=='audio' for s in probe['streams']),'sha256':hashlib.sha256(video.read_bytes()).hexdigest()},'fixed_crop':protocol['appearance_crop'],'audio_scored':False}
ious=[]
for frame in protocol['frames']:
    for view in ['I1','I2','I3','T1']:
        ref_path=reference_root/f'images/{view}/{frame:04d}.png'
        reference=load(ref_path)
        candidate=load(evaluation/f'{"reference" if args.self_control else "candidate"}/masks/{view}/{frame:04d}.png')
        rm,sm=reference[:,:,3]>=.5,candidate[:,:,3]>=.5
        union=rm|sm;intersection=rm&sm
        iou=float(intersection.sum()/union.sum()) if union.any() else 1.
        ious.append(iou)
        row={'IoU':iou,'reference_pixels':int(rm.sum()),'candidate_pixels':int(sm.sum())}
        if view=='T1':
            delivered=np.asarray(Image.open(decoded/f'{frame:04d}.png').convert('RGB'),dtype=np.float32)/255
            x0,y0,x1,y1=protocol['appearance_crop']
            composed_reference = compose(reference)
            r=composed_reference[y0:y1,x0:x1];s=delivered[y0:y1,x0:x1];m=rm[y0:y1,x0:x1]
            assert m.any() and int(m.sum()) == int(rm.sum()), 'Frozen crop must contain reference foreground'
            row['appearance']=metrics(r,s,m)
            if frame==protocol['frames'][0]:
                identity=metrics(r,r,m)
                blank=metrics(r,np.broadcast_to(bg,r.shape).copy(),m)
                assert abs(identity['SSIM']-1)<1e-6
                result['controls']={'identical_reference':identity,'blank_candidate':blank,'empty_candidate_IoU':0}
            comparison_card(composed_reference, delivered, out / 'comparisons' / f'{frame:04d}.jpg')
            replay_file = replay / f'{frame:04d}.png'
            rerendered = compose(load(replay_file))
            if rerendered.shape != delivered.shape:
                raise ValueError(f'T1 re-render frame {frame} has a different resolution')
            difference = np.abs(rerendered - delivered)
            # Separate full-frame and replay-foreground errors for the inspector.
            # A near-uniform background can otherwise mask a changed character.
            replay_foreground = sm | (np.max(np.abs(rerendered - bg), axis=2) > 8 / 255)
            path = out / 'replay-comparisons' / f'{frame:04d}.jpg'
            comparison_card(rerendered, delivered, path)
            replay_report['frames'][str(frame)] = {
                'time_s': frame / 30,
                'mean_absolute_RGB_error': float(difference.mean()),
                'mean_absolute_RGB_error_on_replay_foreground': (
                    float(difference[replay_foreground].mean()) if replay_foreground.any() else None
                ),
                'foreground_pixels': int(replay_foreground.sum()),
                'rerendered_frame_sha256': hashlib.sha256(replay_file.read_bytes()).hexdigest(),
                'export_frame_sha256': hashlib.sha256((decoded / f'{frame:04d}.png').read_bytes()).hexdigest(),
                'comparison': path.relative_to(out).as_posix(),
                'comparison_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        result['frames'].setdefault(str(frame),{})[view]=row
result['mean_IoU']=float(np.mean(ious))
result['mean_SSIM']=float(np.mean([r['T1']['appearance']['SSIM'] for r in result['frames'].values()]))
(out/'image_metrics.json').write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf-8')
(out/'scene-export-consistency.json').write_text(json.dumps(replay_report,indent=2,allow_nan=False),encoding='utf-8')
print(json.dumps({k:v for k,v in result.items() if k.startswith('mean_')},indent=2))

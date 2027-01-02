import argparse,csv,hashlib,json,sys,subprocess
from pathlib import Path
from fractions import Fraction
import numpy as np
from scipy.io import wavfile
from scipy.signal import stft
ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'environment/materials/input.mp4'
FS=32000
class OrganizerMediaError(RuntimeError):
    pass
def pipe(args):
    return subprocess.check_output(args,timeout=120,stderr=subprocess.PIPE)
def probe(path):
    return json.loads(pipe(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)]))
def ff(path,args):
    return pipe(['ffmpeg','-nostdin','-v','error','-xerror','-threads','2','-i',str(path),*args,'-'])
def packet_signature(path):
    data=pipe(['ffprobe','-v','error','-select_streams','v:0','-show_packets','-show_entries','packet=pts_time,dts_time,data_hash','-show_data_hash','sha256','-of','csv=p=0',str(path)])
    return hashlib.sha256(data).hexdigest()
def frames(path):
    raw=ff(path,['-map','0:v','-vf','scale=96:54,format=gray','-vsync','0','-f','rawvideo'])
    return np.frombuffer(raw,np.uint8).reshape(-1,96*54)
def times(path):
    raw=pipe(['ffprobe','-v','error','-select_streams','v:0','-show_entries','frame=best_effort_timestamp_time','-of','json',str(path)])
    return np.array([float(v['best_effort_timestamp_time']) for v in json.loads(raw)['frames']])
def media_gate(path,signature):
    if not path.is_file() or path.is_symlink():raise ValueError('missing video')
    streams=probe(path)['streams'];v,a=[[s for s in streams if s['codec_type']==k] for k in ('video','audio')]
    if len(v)!=1 or len(a)!=1:raise ValueError('stream count')
    v,a=v[0],a[0]
    if (v['width'],v['height'],Fraction(v['avg_frame_rate']),v['codec_name'])!=(1280,720,60,'h264'):raise ValueError('picture format')
    if a['codec_name']!='aac' or a['channels']!=2 or int(a['sample_rate']) not in (44100,48000):raise ValueError('audio format')
    if any(abs(float(s['duration'])-30)>.08 or abs(float(s.get('start_time',0)))>.04 for s in (a,v)):raise ValueError('duration or start time')
    if packet_signature(path)!=signature:
        try:
            original_times=times(SOURCE);original_frames=frames(SOURCE)
        except (OSError,ValueError,KeyError,IndexError,subprocess.SubprocessError) as exc:
            raise OrganizerMediaError('Organizer source picture unavailable: '+str(exc)) from exc
        t=times(path)
        if len(t)!=len(original_times) or np.max(abs(t-original_times))>.009:raise ValueError('picture timing')
        picture=frames(path);err=np.sqrt(np.mean((picture.astype('f')-original_frames)**2,axis=1))
        if np.percentile(err,99)>7 or err.max()>20:raise ValueError('picture content')
    x=np.frombuffer(ff(path,['-vn','-ac','2','-ar',str(FS),'-f','f32le']),'<f4').reshape(-1,2)
    if len(x)<30*FS-640 or not np.isfinite(x).all() or np.max(abs(x))<1e-5:raise ValueError('truncated or silent')
    return np.pad(x,((0,max(0,30*FS-len(x))),(0,0)))[:30*FS]

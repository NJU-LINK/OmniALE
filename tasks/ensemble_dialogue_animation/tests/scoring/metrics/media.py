import json
import subprocess
from fractions import Fraction
from itertools import zip_longest
from pathlib import Path

import numpy as np
from scipy.signal import correlate, correlation_lags
from PIL import Image

from . import captions as cap
from common import sha

def read_panels(film, spec):
    cmd=['ffmpeg','-v','error','-i',str(film),'-map','0:v:0','-vf',
         f"crop={spec['width']}:{spec['subtitle_height']}:0:{spec['picture_height']}",
         '-vsync','0','-pix_fmt','rgb24','-threads','1','-f','rawvideo','pipe:1']
    proc=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    size=spec['width']*spec['subtitle_height']*3
    try:
        while True:
            raw=proc.stdout.read(size)
            if not raw:break
            if len(raw)!=size:raise RuntimeError('Incomplete decoded frame')
            yield np.frombuffer(raw,dtype=np.uint8).reshape(spec['subtitle_height'],spec['width'],3)
        stderr=proc.stderr.read().decode(errors='replace')
        if proc.wait():raise RuntimeError('Video decoding failed: '+stderr[-500:])
    finally:
        if proc.poll() is None:proc.kill();proc.wait()
        proc.stdout.close()
        proc.stderr.close()


def panel_metrics(actual, expected):
    error=np.abs(actual.astype(np.float32)-expected.astype(np.float32)).mean(axis=2)
    # Local tiles catch a wrong/missing glyph that an average over a large black panel hides.
    h,w=error.shape
    tiles=error[:h//8*8,:w//8*8].reshape(h//8,8,w//8,8).mean(axis=(1,3))
    return float(error.mean()),float(tiles.max())


def audio_array(path):
    raw=subprocess.check_output(['ffmpeg','-v','error','-i',str(path),'-map','0:a:0',
                                 '-ar','48000','-ac','2','-f','f32le','pipe:1'])
    return np.frombuffer(raw,dtype='<f4').reshape(-1,2).copy()


def score_audio(film, reference, limits):
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(film)]))['streams']
    audio_stream=next((s for s in probe if s['codec_type']=='audio'), None)
    if audio_stream is None:
        return {'status':'measured','identity_pass':False,'sync_pass':False,'reason':'No audio stream'}
    video_stream=next((s for s in probe if s['codec_type']=='video'),{})
    stream_offset=float(audio_stream.get('start_time',0))-float(video_stream.get('start_time',0))
    a,b=audio_array(reference),audio_array(film)
    n=min(len(a),len(b))
    if n<48000:return {'status':'measured','identity_pass':False,'sync_pass':False,'reason':'Too short'}
    # Sample-resolution diagnostic alignment is required for waveform identity after AAC priming.
    # It never replaces the delivered offset in synchronization scoring.
    am=a[:n].mean(axis=1);bm=b[:n].mean(axis=1)
    corr=correlate(bm,am,mode='full',method='fft')
    lags=correlation_lags(len(bm),len(am),mode='full')
    use=np.abs(lags)<=24000
    lag=int(lags[use][np.argmax(corr[use])])
    if lag>=0:aa=a[:min(len(a),len(b)-lag)];bb=b[lag:lag+len(aa)]
    else:bb=b[:min(len(b),len(a)+lag)];aa=a[-lag:-lag+len(bb)]
    identity=[ncc(aa[:,i],bb[:,i]) for i in range(2)]
    identity_windows=[]
    for start in range(0,len(aa),48000):
        end=min(start+48000,len(aa))
        if end-start>=12000 and np.mean(aa[start:end]**2)>1e-8:
            identity_windows.append(ncc(aa[start:end],bb[start:end]))
    side_ref=aa[:,0]-aa[:,1];side_candidate=bb[:,0]-bb[:,1]
    stereo_has_signal=np.linalg.norm(side_ref)>0.01*np.linalg.norm(aa)
    stereo_ncc=ncc(side_ref,side_candidate) if stereo_has_signal else None
    aligned=[ncc(a[:n,i],b[:n,i]) for i in range(2)]
    per_second=[]
    for start in range(0,n,48000):
        end=min(start+48000,n)
        if end-start>=12000:
            per_second.append(ncc(a[start:end],b[start:end]))
    gain=float(np.sum(a[:n]*b[:n])/max(np.sum(a[:n]*a[:n]),1e-12))
    aligned_gain=float(np.sum(aa*bb)/max(np.sum(aa*aa),1e-12))
    gain_tolerance=limits.get('audio_gain_fit_relative_tolerance',0.01)
    gain_valid=(limits.get('audio_min_gain',0.25)*(1-gain_tolerance)<=aligned_gain<=
                limits.get('audio_max_gain',4.0)*(1+gain_tolerance))
    identity_pass=(min(identity)>=limits['audio_identity_ncc'] and
                   bool(identity_windows) and min(identity_windows)>=limits['audio_window_ncc'] and
                   (not stereo_has_signal or stereo_ncc>=limits['audio_stereo_ncc']) and gain_valid)
    duration_ok=abs(len(a)-len(b))<=limits['audio_duration_samples']
    effective_offset=lag/48000+stream_offset
    sync_pass=bool(identity_pass and abs(effective_offset)*48000<=limits['audio_sync_samples'] and duration_ok)
    return {'status':'measured','identity_pass':bool(identity_pass),'sync_pass':sync_pass,
            'diagnostic_lag_samples':lag,'diagnostic_lag_seconds':lag/48000,
            'stream_offset_seconds':stream_offset,'effective_offset_seconds':effective_offset,
            'identity_window_ncc':identity_windows,'stereo_difference_ncc':stereo_ncc,
            'identity_channel_ncc':identity,'unaligned_channel_ncc':aligned,'unaligned_window_ncc':per_second,
            'gain_fit_at_zero_lag':gain,'reference_samples':len(a),'observed_samples':len(b),
            'aligned_gain':aligned_gain,'gain_valid':gain_valid,
            'gain_fit_relative_tolerance':gain_tolerance,
            'duration_valid':duration_ok,'external_model_calls':0}



def quantized_timeline(stream, frames, pts, fps):
    """Can one constant-rate clock, rounded to whole container ticks, produce every frame?"""
    try:
        tick = Fraction(stream['time_base'])
        stamps = [frame['best_effort_timestamp'] for frame in frames]
    except (KeyError, ValueError, TypeError, ZeroDivisionError):
        return False
    if (tick <= 0 or not stamps or len(stamps) != len(pts)
            or any(type(t) is not int for t in stamps)
            or not all(abs(float(t * tick) - p) <= 1e-6 for t, p in zip(stamps, pts))):
        return False
    # All rounded timestamps must admit a single phase. An arbitrary local
    # one-tick shift cannot be accepted by merely increasing the PTS tolerance.
    errors = [(t - stamps[0]) * tick - Fraction(i, fps) for i, t in enumerate(stamps)]
    low, high = min(errors), max(errors)
    return high - low < tick and max(-low, high) <= Fraction(1, 1000)


def video_contract(film,spec):
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0',
        '-show_streams','-show_frames','-show_entries',
        'stream=codec_name,width,height,r_frame_rate,avg_frame_rate,time_base:'
        'frame=best_effort_timestamp,best_effort_timestamp_time',
        '-of','json',str(film)]))
    streams=probe.get('streams',[]);frames=probe.get('frames',[])
    if not streams:return {'status':'measured','valid':False,'reason':'No video'}
    stream=streams[0];pts=[float(f['best_effort_timestamp_time']) for f in frames if 'best_effort_timestamp_time' in f]
    count_ok=len(pts)==len(frames)==spec['frame_count']
    timeline_ok=bool(pts) and all(abs(t-pts[0]-i/spec['fps'])<=0.00001 for i,t in enumerate(pts))
    if count_ok and not timeline_ok:
        timeline_ok = quantized_timeline(stream, frames, pts, spec['fps'])
    dimensions=(stream.get('width'),stream.get('height'))==(spec['width'],spec['picture_height']+spec['subtitle_height'])
    try:
        fps_ok = all(Fraction(stream.get(k, '0/1')) == spec['fps'] for k in ('r_frame_rate', 'avg_frame_rate'))
    except (ValueError, ZeroDivisionError):
        fps_ok = False
    return {'status':'measured','valid':bool(count_ok and timeline_ok and dimensions),
            'dimensions_valid':dimensions,'frame_count_valid':count_ok,'timeline_valid':timeline_ok,
            'fps_valid':fps_ok,'codec_valid':stream.get('codec_name')=='h264','decoded_frames':len(frames),
            'pts_origin':pts[0] if pts else None,'max_pts_error':max((abs(t-pts[0]-i/spec['fps']) for i,t in enumerate(pts)),default=None)}

def ncc(a, b):
    a = np.asarray(a, dtype=np.float64).ravel()
    b = np.asarray(b, dtype=np.float64).ravel()
    a, b = a - a.mean(), b - b.mean()
    norm = np.linalg.norm(a) * np.linalg.norm(b)
    return float(np.clip(np.dot(a, b) / norm, -1.0, 1.0)) if norm > 1e-10 else 0.0

def frames(movie, width=1280, height=640):
    proc = subprocess.Popen(['ffmpeg', '-v', 'error', '-i', str(movie), '-map', '0:v:0',
                             '-vsync', '0', '-f', 'rawvideo', '-pix_fmt', 'rgb24', 'pipe:1'],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    size = width * height * 3
    try:
        while True:
            raw = proc.stdout.read(size)
            if not raw: break
            if len(raw) != size: raise ValueError('Incomplete video frame')
            yield np.frombuffer(raw, np.uint8).reshape(height, width, 3)
        error = proc.stderr.read()
        if proc.wait(): raise ValueError('Video decode error: ' + error.decode(errors='replace')[-300:])
    finally:
        if proc.poll() is None: proc.kill(); proc.wait()
        proc.stdout.close()
        proc.stderr.close()


def compare_movies(a, b, limits, frame_count):
    import itertools
    count = 0; bad = []; means = []; tiles = []
    for i, (x, y) in enumerate(itertools.zip_longest(frames(a), frames(b))):
        if x is None or y is None: bad.append(i); continue
        count += 1
        mean, tile = panel_metrics(x, y); means.append(mean); tiles.append(tile)
        if mean > limits['video_mean_error'] or tile > limits['video_tile_error']: bad.append(i)
    return {'passed': count == frame_count and not bad, 'frames': count, 'bad_frames': bad,
            'max_mean': max(means, default=None), 'max_tile': max(tiles, default=None)}

def picture_frames(path,wanted):
    if path.is_dir():return {f:Image.open(path/f'{f:04d}.png').convert('RGB') for f in wanted}
    wanted = sorted(wanted)
    filt='select='+ '+'.join(f'eq(n\\,{f})' for f in wanted)+',crop=1280:536:0:0'
    raw=subprocess.check_output(['ffmpeg','-v','error','-i',str(path),'-vf',filt,'-vsync','0','-pix_fmt','rgb24','-threads','1','-f','rawvideo','pipe:1'])
    size=1280*536*3
    if len(raw)!=len(wanted)*size:raise ValueError('Frame evidence incomplete')
    return {f:Image.frombytes('RGB',(1280,536),raw[i*size:(i+1)*size]) for i,f in enumerate(wanted)}

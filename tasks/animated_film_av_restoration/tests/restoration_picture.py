"""Measure the published picture, repair layer and AV-preview contracts on the host."""
import hashlib
import json
import subprocess
import sys
from itertools import zip_longest
from pathlib import Path
import numpy as np
import jsonschema

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tests/legacy/picture'))
from grade26 import evaluate_picture
from media import frames, probe
from spring_quality import picture_scores

def evaluate(submission):
    materials = ROOT/'environment/materials'
    manifest = json.loads((submission/'submission.json').read_text())
    jsonschema.validate(manifest,json.loads((materials/'output_schema.json').read_text()))
    files = {'master':'restored.mkv','repair':'repair.mkv','preview':'preview.mp4','project':'project.json','report':'report.json',
             'audio':'restored_audio.wav','av_preview':'restored_av.mp4','audio_report':'audio_report.json'}
    if manifest['files'] != files:
        raise ValueError('Submission file map must match the named deliverables.')
    result = evaluate_picture(ROOT, submission)
    hard = result['hard_failures']
    if result['environment_errors']:
        raise RuntimeError(', '.join(result['environment_errors']))
    if not result['automatic_scores']:
        return result

    info = probe(submission/'restored_av.mp4')
    video = [s for s in info['streams'] if s['codec_type']=='video']
    audio = [s for s in info['streams'] if s['codec_type']=='audio']
    if len(video)!=1 or len(audio)!=1 or video[0]['codec_name']!='h264' or audio[0]['codec_name']!='aac' or (video[0]['width'],video[0]['height'],video[0]['avg_frame_rate'])!=(640,338,'24/1') or (audio[0].get('channels'),audio[0].get('sample_rate'))!=(2,'48000'):
        hard.append('av_preview_format')
    maximum_error, count = 0.0, 0
    for master,preview in zip_longest(frames(submission/'restored.mkv'),frames(submission/'restored_av.mp4')):
        if master is None or preview is None or master.shape != preview.shape:
            hard.append('av_preview_frame_mismatch')
            break
        maximum_error = max(maximum_error,float(np.abs(master.astype(np.int16)-preview).mean()/255))
        count += 1
    if count!=624 or maximum_error>0.025:
        hard.append('av_preview_picture_not_master')
    result['metrics']['av_preview_picture']={'frames':count,'maximum_frame_mae':maximum_error}
    result['picture_objective_breakdown']=picture_scores(result['metrics'])
    from restoration_weighting import picture_points
    result['picture_objective_breakdown'] = picture_points('15', result['metrics'])
    result['picture_objective_points'] = sum(result['picture_objective_breakdown'].values())
    return result

def preview_audio(submission):
    from scipy.io import wavfile
    path=submission/'restored_audio.wav'
    rate,pcm=wavfile.read(path)
    metadata_ok=pcm.dtype==np.int16 and pcm.shape==(1248000,2) and rate==48000
    if not metadata_ok:
        return {'hard_failures':['pcm_master_format']}
    data=subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(submission/'restored_av.mp4'),'-map','0:a:0','-f','f32le','-ac','2','-ar','48000','-'],capture_output=True,check=True,timeout=120).stdout
    preview=np.frombuffer(data,dtype='<f4').reshape(-1,2)
    extra=len(preview)-len(pcm)
    if not 0<=extra<=1024:
        return {'extra_sample_frames':extra,'hard_failures':['av_preview_audio_duration']}
    target=pcm.astype(np.float64)/32768
    snr=10*np.log10(max(np.mean(target**2),1e-15)/max(np.mean((preview[:len(target)]-target)**2),1e-15))
    return {'extra_sample_frames':extra,'snr_db':float(snr),'hard_failures':[] if snr>=25 else ['av_preview_audio_not_master']}

def digest(path):
    with path.open('rb') as fp:
        return hashlib.file_digest(fp,'sha256').hexdigest()

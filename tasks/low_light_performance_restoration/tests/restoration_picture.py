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
from common import picture_corr

def evaluate(submission):
    materials = ROOT/'environment/materials'
    manifest = json.loads((submission/'submission.json').read_text())
    jsonschema.validate(manifest,json.loads((materials/'output_schema.json').read_text()))
    files = {'master':'restored.mkv','repair':'repair.mkv','preview':'preview.mp4','project':'project.json','report':'report.json',
             'audio':'restored_audio.wav','av_preview':'restored_av.mp4','audio_report':'audio_report.json'}
    if manifest['files'] != files:
        raise ValueError('Submission file map must match the named deliverables.')
    result = evaluate_picture(ROOT, submission)
    if result['environment_errors']:
        raise RuntimeError(', '.join(result['environment_errors']))
    if result['automatic_scores']:
        rubric = json.loads((ROOT/'tests/legacy_rubric.json').read_text())
        result['picture_score_version'] = rubric['version']
        result['picture_objective_breakdown'] = result['automatic_scores']
        result['picture_objective_points'] = sum(result['automatic_scores'].values())
    return result


def preview_video(master, path, streams, silent):
    video = [v for v in streams if v['codec_type'] == 'video']
    if len(video) != 1 or (silent and any(v['codec_type']=='audio' for v in streams)):
        return {'failures':['video_stream_count_or_not_silent']}
    v = video[0]
    if (v.get('width'), v.get('height'), v.get('codec_name'), v.get('avg_frame_rate')) != (640,338,'h264','24/1'):
        return {'failures':['video_format']}
    # A bad AAC duration must not also penalize a correct video stream.
    try:
        if 'duration' in v and not abs(float(v['duration'])-26.) <= .08:
            return {'failures':['video_duration']}
    except (TypeError, ValueError):
        return {'failures':['video_duration']}
    maximum, minimum, count = 0., 1., 0
    for y, p in zip_longest(frames(master),frames(path)):
        if y is None or p is None or y.shape != p.shape:
            return {'failures':['frame_mismatch'], 'matched_frames':count}
        maximum = max(maximum, float(np.abs(y.astype(np.int16)-p).mean()/255))
        if silent:
            minimum = min(minimum, picture_corr(p,y))
        count += 1
    details = dict(frames=count, maximum_frame_mae=maximum, failures=[])
    if silent:
        details['minimum_frame_correlation'] = minimum
    if count != 624 or maximum > .025 or minimum < .97:
        details['failures'].append('picture_not_master')
    return details


def preview_checks(submission):
    results = {}
    for name, key in [('preview.mp4','silent_picture'), ('restored_av.mp4','av_picture')]:
        path = submission / name
        silent = key == 'silent_picture'
        try:
            streams = probe(path)['streams'] if path.is_file() else []
        except (subprocess.CalledProcessError, KeyError, ValueError):
            streams = []
        results[key] = preview_video(submission/'restored.mkv',path,streams,silent)
        if not silent:
            audio = [a for a in streams if a['codec_type']=='audio']
            if len(audio)!=1 or (audio[0]['codec_name'],audio[0].get('channels'),audio[0].get('sample_rate'))!=('aac',2,'48000'):
                results['av_audio'] = {'failures':['missing_or_invalid_aac']}
            else:
                try:
                    results['av_audio'] = preview_audio(submission)
                except (subprocess.CalledProcessError, ValueError):
                    results['av_audio'] = {'failures':['audio_decode_error']}
    return results


def delivery_points(picture, sound, checks, fractions):
    # Never award points for packaging a master with zero recoverable quality.
    def factor(names):
        return 1 - sum(fractions[k] for k in names if checks[k]['failures'])
    return picture * factor(('silent_picture','av_picture')), sound * factor(('av_audio',))


def preview_audio(submission):
    from scipy.io import wavfile
    path=submission/'restored_audio.wav'
    rate,pcm=wavfile.read(path)
    metadata_ok=pcm.dtype==np.int16 and pcm.shape==(1248000,2) and rate==48000
    if not metadata_ok:
        return {'failures':['pcm_master_format']}
    data=subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(submission/'restored_av.mp4'),'-map','0:a:0','-t','26.1','-f','f32le','-ac','2','-ar','48000','-'],capture_output=True,check=True,timeout=120).stdout
    preview=np.frombuffer(data,dtype='<f4').reshape(-1,2)
    extra=len(preview)-len(pcm)
    if not 0<=extra<=1024:
        return {'extra_sample_frames':extra,'failures':['av_preview_audio_duration']}
    target=pcm.astype(np.float64)/32768
    snr=10*np.log10(max(np.mean(target**2),1e-15)/max(np.mean((preview[:len(target)]-target)**2),1e-15))
    return {'extra_sample_frames':extra,'snr_db':float(snr),'failures':[] if snr>=25 else ['av_preview_audio_not_master']}

def digest(path):
    with path.open('rb') as fp:
        return hashlib.file_digest(fp,'sha256').hexdigest()

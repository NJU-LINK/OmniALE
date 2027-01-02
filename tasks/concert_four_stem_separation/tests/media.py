import hashlib
import json
import subprocess
from fractions import Fraction
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'environment/materials/input.mp4'
FS = 32000


class OrganizerMediaError(RuntimeError):
    pass


def pipe(args):
    return subprocess.check_output(args, timeout=120, stderr=subprocess.PIPE)


def probe(path):
    return json.loads(pipe(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)]))


def ff(path, args):
    return pipe(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-threads', '2', '-i', str(path), *args, '-'])


def packet_signature(path):
    packets = pipe(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_packets',
                    '-show_entries', 'packet=pts_time,dts_time,data_hash', '-show_data_hash',
                    'sha256', '-of', 'csv=p=0', str(path)])
    return hashlib.sha256(packets).hexdigest()


def frames(path):
    data = ff(path, ['-map','0:v','-vf','scale=96:54,format=gray','-vsync','0','-f','rawvideo'])
    return np.frombuffer(data, np.uint8).reshape(-1, 96 * 54)


def times(path):
    data = pipe(['ffprobe','-v','error','-select_streams','v:0','-show_entries',
                 'frame=best_effort_timestamp_time','-of','json',str(path)])
    return np.array([float(frame['best_effort_timestamp_time']) for frame in json.loads(data)['frames']])


def verify_picture(path, signature):
    if packet_signature(path) == signature:
        return
    try:
        source_time = times(SOURCE)
        source_picture = frames(SOURCE)
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as exc:
        raise OrganizerMediaError('Cannot decode original picture') from exc
    candidate_time = times(path)
    if candidate_time.shape != source_time.shape or not np.all(np.isfinite(candidate_time)):
        raise ValueError('picture frame count')
    if np.max(np.abs(candidate_time - source_time)) > 0.009000001:
        raise ValueError('picture timing')
    picture = frames(path)
    if picture.shape != source_picture.shape:
        raise ValueError('decoded frame count')
    error = np.sqrt(np.mean((picture.astype('f') - source_picture) ** 2, axis=1))
    if np.percentile(error, 99) > 7 or error.max() > 20:
        raise ValueError('picture content')


def media_gate(path, signature):
    if not path.is_file() or path.is_symlink():
        raise ValueError('missing or linked video')
    info = probe(path)
    if 'mp4' not in info['format']['format_name'].split(',') or info['format'].get('tags', {}).get('major_brand', '').strip() == 'qt':
        raise ValueError('MP4 required')
    streams = info['streams']
    if len(streams) != 2 or {s['codec_type'] for s in streams} != {'audio','video'}:
        raise ValueError('expected one video and one audio stream')
    audio, video = sorted(streams, key=lambda s: s['codec_type'])
    if (video['width'], video['height'], Fraction(video['avg_frame_rate']), video['codec_name']) != (1280,720,30,'h264'):
        raise ValueError('picture format')
    if any(float(row.get('rotation', 0)) % 360 for row in video.get('side_data_list', [])):
        raise ValueError('rotated picture')
    if audio['codec_name'] != 'aac' or audio['channels'] != 2 or int(audio['sample_rate']) not in (44100,48000):
        raise ValueError('audio format')
    for stream in streams:
        if abs(Fraction(stream['duration']) - 30) > Fraction(8,100) or abs(Fraction(stream.get('start_time','0'))) > Fraction(4,100):
            raise ValueError('duration or start time')
    verify_picture(path, signature)
    raw = ff(path, ['-vn','-ac','2','-ar',str(FS),'-f','f32le'])
    samples = np.frombuffer(raw, '<f4').reshape(-1, 2)
    if len(samples) < 30*FS - 640 or not np.isfinite(samples).all() or np.max(np.abs(samples)) < 1e-5:
        raise ValueError('truncated or silent audio')
    return np.pad(samples, ((0,max(0,30*FS-len(samples))),(0,0)))[:30*FS]

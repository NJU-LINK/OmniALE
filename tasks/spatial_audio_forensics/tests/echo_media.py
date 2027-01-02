"""Verify evidence containers and each original audio channel independently."""
import json
import subprocess

import numpy as np


def run(*args):
    return subprocess.run(args, capture_output=True, check=True, timeout=60).stdout


def inspect(path):
    return json.loads(run('ffprobe', '-v', 'error', '-show_streams', '-show_format',
                          '-of', 'json', str(path)))


def samples(path, at, size):
    # Decode continuously before trimming: fast AAC seeking can change priming.
    # Keep channel indices; a mono downmix can hide swapped spatial channels.
    raw = run('ffmpeg', '-nostdin', '-v', 'error', '-i', str(path), '-map', '0:a:0',
              '-af', f'atrim=start={at}:duration={size},aresample=8000',
              '-f', 'f32le', '-')
    return np.frombuffer(raw, dtype='<f4').reshape(-1, 4)


def source_audio_matches(source, evidence, start, duration):
    clip = min(1.0, duration)
    for offset in sorted({0.0, max(0, (duration-clip)/2), max(0, duration-clip)}):
        expected = samples(source, start+offset, clip)
        actual = samples(evidence, offset, clip)
        length = min(len(expected), len(actual))
        if length < len(expected)-240 or not length:
            return False
        expected, actual = expected[:length], actual[:length]
        if not np.isfinite(actual).all() or not np.isfinite(expected).all():
            return False
        for channel in range(4):
            ref, got = expected[:, channel], actual[:, channel]
            if np.linalg.norm(ref) < .0001:
                if np.linalg.norm(got) > .01:
                    return False
            else:
                if np.array_equal(ref, got):
                    continue
                if np.std(ref) == 0 or np.std(got) == 0:
                    return False
                correlation = np.corrcoef(ref, got)[0, 1]
                if not np.isfinite(correlation) or correlation < .8:
                    return False
    return True


def evidence_result(source, folder, row):
    length = row['end_s'] - row['start_s']
    original, preview = folder/row['path'], folder/row['preview_path']
    try:
        for path, channels, is_preview in ((original, 4, False), (preview, 2, True)):
            data = inspect(path)
            streams = data['streams']
            videos = sum(x['codec_type'] == 'video' for x in streams)
            if (is_preview and videos != 1) or (not is_preview and videos not in (0, 1)):
                return False, f"{path.name}: expected {'one' if is_preview else 'zero or one'} video stream"
            audio = [x for x in streams if x['codec_type'] == 'audio']
            if len(audio) != 1 or audio[0].get('channels') != channels:
                return False, f'{path.name}: expected one {channels}-channel audio stream'
            if abs(float(data['format']['duration'])-length) > .15:
                return False, f'{path.name}: duration differs from manifest interval by more than 0.15 s'
        if row['start_s'] == 0 and row['sha256'] == row['source_sha256']:
            return True, 'Original source file and stereo preview verified'
        if not source_audio_matches(source, original, row['start_s'], length):
            return False, f'{original.name}: original channel samples do not match source interval'
        return True, 'Four-channel evidence and stereo video preview verified'
    except (ValueError, KeyError, subprocess.CalledProcessError) as exc:
        return False, f'{row.get("evidence_id", "?")}: {type(exc).__name__}: {str(exc)[:200]}'


def verify_evidence(source, folder, row):
    return evidence_result(source, folder, row)[0]

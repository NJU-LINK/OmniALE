#!/usr/bin/env python3
"""Independently render and verify submitted meeting media."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np

from measure_resolve import captions, ff, format_info

# Import only the renderer shipped with the trusted task package.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'environment/materials'))
from render_timeline import render


def video_frames(path):
    pixels = ff('-i', path, '-map', '0:v:0', '-vf', 'fps=25,scale=96:54',
                '-pix_fmt', 'rgb24', '-c:v', 'rawvideo', '-threads', 1, '-f', 'rawvideo')
    return np.frombuffer(pixels, dtype=np.uint8).reshape(-1, 96 * 54 * 3)


def picture_matches(actual, expected):
    a, b = video_frames(actual), video_frames(expected)
    if not len(a) or a.shape != b.shape:
        return False
    for start in range(0, len(a), 100):
        error = np.abs(a[start:start + 100].astype(np.int16) - b[start:start + 100])
        if np.any(error.mean(axis=1) > 2.0) or np.any((error > 12).mean(axis=1) > 0.01):
            return False
    return True


def full_audio(path):
    pcm = ff('-i', path, '-map', '0:a:0', '-ar', 48000, '-ac', 1, '-f', 'f32le')
    return np.frombuffer(pcm, dtype='<f4')


def audio_matches(actual, expected, max_relative_error, absolute_floor):
    a, b = full_audio(actual), full_audio(expected)
    if not len(a) or len(a) != len(b):
        return False
    for start in range(0, len(a), 4800):
        observed, reference = a[start:start + 4800], b[start:start + 4800]
        error = np.sqrt(np.mean((observed - reference) ** 2))
        tolerance = max(absolute_floor, max_relative_error * np.sqrt(np.mean(reference ** 2)))
        if not error <= tolerance:
            return False
    return True


def stream_types_match(final, mix):
    streams = format_info(final)['streams']
    if sorted(s['codec_type'] for s in streams) not in (['audio', 'subtitle', 'video'], ['audio', 'video']):
        return False
    if next(s['channels'] for s in streams if s['codec_type'] == 'audio') != 1:
        return False
    if next((s['codec_name'] for s in streams if s['codec_type'] == 'subtitle'), 'mov_text') != 'mov_text':
        return False
    streams = format_info(mix)['streams']
    return len(streams) == 1 and streams[0].get('channels') == 1


def verify(submission, materials):
    final, mix = submission / 'final.mp4', submission / 'mix.wav'
    if not stream_types_match(final, mix):
        return {'engineering_gate': False, 'error': 'Expected one video, one mono AAC, optional mov_text, and a mono WAV'}
    embedded = any(stream['codec_type'] == 'subtitle' for stream in format_info(final)['streams'])
    with TemporaryDirectory(prefix='meeting-replay-') as tmp:
        replay = Path(tmp)
        render(materials, submission / 'edit_map.json', submission / 'subtitles.srt', replay)
        expected_final, expected_mix = replay / 'final.mp4', replay / 'mix.wav'
        subtitle_track = captions(expected_final)
        checks = {
            'picture': picture_matches(final, expected_final),
            'film_audio': audio_matches(final, expected_final, 0.06, 0.001),
            'pcm_mix': audio_matches(mix, expected_mix, 0.035, 0.0005),
            'subtitles': bool(subtitle_track) and (not embedded or captions(final) == subtitle_track),
        }
    return {'engineering_gate': all(checks.values()), 'replay_checks': checks,
            'caption_source': 'embedded' if embedded else 'verified_srt'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('submission', type=Path)
    parser.add_argument('trusted_materials', type=Path)
    args = parser.parse_args()
    try:
        report = verify(args.submission, args.trusted_materials)
    except ValueError as error:
        report = {'engineering_gate': False, 'error': str(error)}
    print(json.dumps(report, ensure_ascii=False, allow_nan=False))


if __name__ == '__main__':
    main()

"""Export the fixed audio-only listening units for the drum evaluator."""

import argparse
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import wave

import numpy as np

from delivery_checks import (
    CHANGES_SCHEMA, FRAME_BYTES, HERE, REGIONS, SAMPLE_RATE, measure_edits, read_changes, strict_json, windows,
)
from review_io import hashes

QUALITY_LABELS = ('before', 'inside', 'after')


def pcm24_to_pcm16(pcm):
    """Convert packed little-endian signed 24-bit PCM bytes to 16-bit PCM bytes."""
    if len(pcm) % 3:
        raise ValueError('Expected packed 24-bit PCM bytes')
    if not pcm:
        return b''
    octets = np.frombuffer(pcm, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
    signed = octets @ np.array([1, 256, 65536], dtype=np.int32)
    signed = (signed ^ 0x800000) - 0x800000
    return np.clip((signed + 128) >> 8, -32768, 32767).astype('<i2').tobytes()


def write_audio(path, repaired, start, end):
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((2, 2, SAMPLE_RATE, 0, 'NONE', 'not compressed'))
        stream.writeframes(pcm24_to_pcm16(repaired[start * FRAME_BYTES:end * FRAME_BYTES]))


def prepare(args, target):
    schema = strict_json(CHANGES_SCHEMA)
    manifest = hashes(args.submission)
    changes = read_changes(args.submission, schema, args.ffprobe, args.tool_timeout,
                           args.infrastructure_attempts)
    edges, repaired = measure_edits(args.submission, args.materials, changes, args.ffmpeg,
                                    args.tool_timeout, args.infrastructure_attempts)
    truth = strict_json(HERE / 'ground_truth/event_checklist_50.json')['regions']
    prompt = (HERE / 'judge_prompts/quality.txt').read_text(encoding='utf-8')
    plan = []
    for region in REGIONS:
        edit = edges[region]
        slices = windows(truth[region], edit, len(repaired) // FRAME_BYTES)
        media = []
        timing = {}
        for label in QUALITY_LABELS:
            start, end = slices[label]
            filename = f'{region}_{label}.wav'
            write_audio(target / filename, repaired, start, end)
            media.append({'label': label, 'path': filename})
            timing[label] = {'duration_s': (end - start) / SAMPLE_RATE}
        unit = f'{region}_quality'
        name = f'{unit}.md'
        (target / name).write_text(prompt + '\n' + json.dumps(timing, ensure_ascii=False) + '\n',
                                   encoding='utf-8')
        plan.append({'id': unit, 'prompt': name, 'media': media, 'max_output_tokens': 8192})
    if hashes(args.submission) != manifest:
        raise ValueError('Submission changed during blind-packet preparation')
    (target / 'judge-plan.json').write_text(json.dumps({'units': plan}, indent=2) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--submission', required=True, type=Path)
    parser.add_argument('--materials', required=True, type=Path)
    parser.add_argument('--output-dir', required=True, type=Path)
    parser.add_argument('--ffmpeg', default=shutil.which('ffmpeg'))
    parser.add_argument('--ffprobe', default=shutil.which('ffprobe'))
    parser.add_argument('--tool-timeout', type=int, default=120)
    parser.add_argument('--infrastructure-attempts', type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    args.submission = args.submission.resolve()
    output = args.output_dir.resolve()
    if output.exists() or output.is_relative_to(args.submission):
        parser.error('Use a fresh packet directory outside the submission')
    if not args.ffmpeg or not args.ffprobe:
        parser.error('FFmpeg and FFprobe are required')
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='drum-review-', dir=output.parent) as staging:
        target = Path(staging) / 'packet'
        target.mkdir()
        prepare(args, target)
        target.rename(output)


if __name__ == '__main__':
    main()

"""Isolated preview rebuild and decoded picture comparison for the meeting task."""
import json
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path

import numpy as np


def replay(submission, materials, omitted, verify):
    if not shutil.which('docker'):
        raise RuntimeError('Docker is unavailable for isolated submission rebuild')
    manifest = json.loads((submission/'rebuild.json').read_text(encoding='utf-8-sig'))
    with tempfile.TemporaryDirectory(prefix='offline-rebuild-') as work:
        root = Path(work).resolve()
        package, output = root/'submission', root/'output'
        shutil.copytree(submission, package, ignore=shutil.ignore_patterns(*omitted))
        output.mkdir()
        replacements = {'{python}': 'python3', '{input}': '/workspace/materials',
                        '{submission}': '/submission', '{output}': '/rebuild'}
        argv = []
        for value in manifest['argv']:
            for key, substitute in replacements.items():
                value = value.replace(key, substitute)
            argv.append(value)
        name = 'meeting-' + uuid.uuid4().hex
        command = ['docker', 'run', '--rm', '--name', name, '--pull=never',
                   '--network=none', '--read-only', '--cap-drop=ALL',
                   '--security-opt=no-new-privileges', '--workdir=/submission',
                   '--user', f'{os.getuid()}:{os.getgid()}',
                   '--memory=8g', '--cpus=4', '--pids-limit=256', '--tmpfs=/tmp:size=1g']
        for local, dest, options in ((package, '/submission', ''), (output, '/rebuild', ''),
                                     (materials.resolve(), '/workspace/materials', ',readonly')):
            command.extend(['--mount', f'type=bind,src={local},dst={dest}'+options])
        with tempfile.TemporaryFile() as log:
            try:
                process = subprocess.run([*command, 'omniale:v1.0', *argv],
                                         stdout=subprocess.DEVNULL, stderr=log, timeout=420)
            except subprocess.TimeoutExpired:
                subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=20)
                raise
            log.seek(max(0, log.tell()-512))
            detail = log.read().decode('utf-8', 'replace')
        if process.returncode == 125:
            raise RuntimeError('Rebuild container could not start: '+detail)
        if process.returncode:
            return False, f'Rebuild command exited {process.returncode}: {detail}'
        rebuilt = output/'preview.mp4'
        if rebuilt.is_symlink() or not rebuilt.is_file() or not rebuilt.stat().st_size:
            return False, 'Rebuild did not create a regular preview.mp4'
        return verify(output)


def frames(path, *, count=6487):
    """Keep every displayed frame, including duplicates. No frame-rate conversion."""
    vf = 'scale=160:90,format=gray'
    with tempfile.TemporaryDirectory(prefix='render-') as directory:
        args = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-threads', '2',
                '-filter_threads', '1', '-i', str(path.resolve()), '-map', '0:v:0', '-an',
                '-vf', vf, '-vsync', '0', '-frames:v', str(count+1),
                '-f', 'rawvideo', '-threads', '1', '-']
        raw = subprocess.run(args, capture_output=True, check=True, cwd=directory, timeout=160).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, 90, 160)


def picture_correlation(left, right):
    if left.shape != right.shape or not len(left):
        return None
    # Avoid allocating a float64 covariance matrix of two entire videos.
    x = y = xx = yy = xy = 0.
    for pos in range(0, len(left), 64):
        a = left[pos:pos+64].astype(np.float32)
        b = right[pos:pos+64].astype(np.float32)
        x += a.sum(dtype=np.float64)
        y += b.sum(dtype=np.float64)
        xx += (a*a).sum(dtype=np.float64)
        yy += (b*b).sum(dtype=np.float64)
        xy += (a*b).sum(dtype=np.float64)
    n = left.size
    d = np.sqrt(max(0., xx-x*x/n)*max(0., yy-y*y/n))
    return float((xy-x*y/n)/d) if d else None


def matching_picture(candidate, reference, minimum_correlation=.99):
    left, right = frames(candidate), frames(reference)
    if len(left) != 6487 or len(right) != 6487:
        return False
    value = picture_correlation(left, right)
    return bool(value is not None and value >= minimum_correlation)

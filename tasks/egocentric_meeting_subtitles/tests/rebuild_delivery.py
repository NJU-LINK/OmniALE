"""Isolated preview rebuild and source/ASS comparison for the meeting task."""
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


def frames(path, *, ass=None, count=3755):
    """Keep every displayed frame, including duplicates. No frame-rate conversion."""
    vf = 'scale=160:90,format=gray'
    with tempfile.TemporaryDirectory(prefix='render-') as directory:
        if ass is not None:
            shutil.copyfile(ass, Path(directory)/'delivered.ass')
            vf = 'ass=delivered.ass,' + vf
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
    value = picture_correlation(frames(candidate), frames(reference))
    return value is not None and value >= minimum_correlation


def preview_evidence(source, rendered, candidate, cues, fps=25):
    """Compare the time-aligned background and the shape of the rendered changes."""
    if candidate.shape != source.shape or rendered.shape != source.shape or not len(source):
        return dict(source_picture=False, burn_in=False, frames=len(candidate))
    active = np.zeros(len(source), dtype=bool)
    times = np.arange(len(source))/fps
    for row in cues:
        active |= (times >= row['start']) & (times < row['end'])
    errors, top_changes, ink, similarity = [], [], [], []
    for pos in range(0, len(source), 64):
        part = slice(pos, pos+64)
        clean = source[part].astype(np.int16)
        expected = rendered[part] - clean
        observed = candidate[part] - clean
        delta = np.abs(observed)
        errors.extend(delta.mean(axis=(1, 2)))
        top_changes.extend((delta[:, :60] > 16).sum(axis=(1, 2)))
        # A little spatial slack for compression and font rasterization differences.
        def masks(diff):
            mask = np.abs(diff[:, 61:]) > 14
            padded = np.pad(mask, ((0, 0), (1, 1), (1, 1)))
            near = np.logical_or.reduce([padded[:, i:i+29, j:j+160]
                                         for i in range(3) for j in range(3)])
            return mask, near
        target, target_near = masks(expected)
        seen, seen_near = masks(observed)
        ink.extend(target.sum(axis=(1, 2)))
        hits = (target & seen_near).sum(axis=(1, 2)) + (seen & target_near).sum(axis=(1, 2))
        similarity.extend(hits / np.maximum(1, target.sum(axis=(1, 2)) + seen.sum(axis=(1, 2))))
    visible = (np.asarray(ink) >= 3) & (np.asarray(similarity) >= .60) & active
    active_count = int(active.sum())
    coverage = int(visible.sum()) / max(1, active_count)
    corr = picture_correlation(source[:, :60], candidate[:, :60])
    top_dirty = int((np.asarray(top_changes) > 8).sum())
    max_error = float(max(errors))
    return dict(frames=len(source), source_top_corr=corr, max_frame_mae=max_error,
                changed_top_frames=top_dirty, active_frames=active_count,
                matched_frames=int(visible.sum()), burn_coverage=coverage,
                source_picture=bool(corr is not None and corr >= .99 and max_error <= 8
                                    and top_dirty <= .01*len(source)),
                burn_in=coverage >= .95)

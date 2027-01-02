"""Offline renderer loop. Its volume carries sealed submissions and public parameters."""
import json
import subprocess
import time
from pathlib import Path

from common import manifest, read, write
import postproduction


def execute(job):
    request, spec = read(job / 'request.json'), read(job / 'spec.json')
    frame_count = spec['frame_count']
    if type(frame_count) is not int or not 1 <= frame_count <= 10000:
        raise ValueError('Invalid clip length')
    submission, output = job / 'submission', job / 'output'
    before = manifest(submission)
    output.mkdir(exist_ok=True)
    start = time.monotonic()
    returncode = 1
    try:
        with (job / 'render.log').open('w', encoding='utf8') as log:
            if request['kind'] == 'sprite-postproduction':
                print('Offline Shotcut replay and native subtitle controls', file=log, flush=True)
                postproduction.execute(submission, output, frame_count, verified_font=spec.get('verified_font', True))
                returncode = 0
            elif request['kind'] == 'sprite-project':
                frames = spec['frames']
                if (not frames or any(type(frame) is not int or not 0 <= frame < frame_count for frame in frames)
                        or frames != sorted(set(frames))):
                    raise ValueError('Invalid extraction frames')
                command = ['blender', '-b', '--factory-startup', '--disable-autoexec', '-t', '4',
                           '--python-exit-code', '2', '--python', str(Path(__file__).with_name('extract_scene.py')),
                           '--', '--submission', str(submission), '--out', str(output), '--render',
                           '--frame-count', str(frame_count), '--frames', ','.join(map(str, frames)),
                           '--render-device', spec.get('device', 'auto')]
                if 'ablation' in spec:
                    command.extend(['--ablation', json.dumps(spec['ablation'])])
                returncode = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT,
                                            timeout=min(int(request['timeout']), 7200)).returncode
            else:
                raise ValueError('Unknown render stage')
    finally:
        unchanged = False
        try:
            unchanged = manifest(submission) == before
        finally:
            write(output / 'manifest.json', {
                'status': 'extracted' if returncode == 0 and unchanged else 'failed',
                'sealed_unchanged': unchanged,
                'sealed_files': [{'path': path, 'sha256': digest} for path, digest in before.items()],
            })
    return {'returncode': returncode if unchanged else 1, 'elapsed_seconds': time.monotonic() - start}

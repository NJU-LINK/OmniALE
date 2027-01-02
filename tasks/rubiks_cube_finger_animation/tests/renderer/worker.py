"""Offline rendering worker. It receives sealed bytes and frame requests."""
import math
from pathlib import Path
import subprocess

from common import manifest, read, write
from cube import FRAME_COUNT
from post import replay

KINDS = {'rubik-geometry': 'geometry', 'rubik-replay': 'replay', 'rubik-auxiliary': 'auxiliary', 'rubik-post': 'post'}


def validate_body_poses(spec):
    if 'body_poses' not in spec:
        return
    poses = spec['body_poses']
    if not isinstance(poses, dict) or poses.keys() != {str(frame) for frame in spec['frames']}:
        raise ValueError('Expected one stable body pose per auxiliary frame')
    for pose in poses.values():
        origin, rotation = pose['origin'], pose['rotation']
        if (len(origin) != 3 or len(rotation) != 3 or any(len(row) != 3 for row in rotation)
                or not all(math.isfinite(x) for x in (*origin, *(x for row in rotation for x in row)))):
            raise ValueError('Invalid auxiliary body pose')


def execute(job, output, kind, spec, timeout, log):
    mode = KINDS[kind]
    submission = job/'submission'
    before = manifest(submission)
    output.mkdir(exist_ok=True)
    if mode == 'post':
        replay(submission, output, spec['font_sha256'])
    else:
        for key in ('frames','occlusion'):
            if any(type(f) is not int or not 1 <= f <= FRAME_COUNT for f in spec.get(key,[])):
                raise ValueError('Invalid Blender frame request')
        if mode == 'auxiliary':
            validate_body_poses(spec)
        for index, anchor in enumerate(spec.get('anchors', [])):
            if (anchor['id'] != index or type(anchor['frame']) is not int or
                    not 1 <= anchor['frame'] <= FRAME_COUNT or not isinstance(anchor['camera'], str)):
                raise ValueError('Invalid named camera request')
        command=['blender','-b','-t','4','--factory-startup','--disable-autoexec',
                 '--python-exit-code','55','--python',str(Path(__file__).with_name('scene.py')),'--',
                 str(submission),str(output),mode,str(job/'spec.json')]
        subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=timeout)
    if manifest(submission) != before:
        raise ValueError('Renderer input changed during replay')
    if not (output / f'{mode}.json').is_file():
        raise ValueError('Renderer returned no stage receipt')



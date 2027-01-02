"""Execute the portable reconstruction and compare its decoded result."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from itertools import zip_longest
import shutil

import numpy as np
from media import frames, probe

# Run as the image UID, then make only its regular replay output host-readable.
# O_NOFOLLOW plus descriptor-based chmod avoids following candidate symlinks.
CANDIDATE_RUNNER = """
import errno, os, stat, subprocess, sys
result = subprocess.run([sys.executable, *sys.argv[1:]])
if result.returncode:
    # Do not let the submitted script impersonate Docker exit codes 125-127.
    print('replay.py exit:', result.returncode, file=sys.stderr)
    sys.exit(40)
try:
    fd = os.open('/output/replay.mkv', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
except OSError as exc:
    if exc.errno in (errno.ENOENT, errno.ELOOP, errno.EACCES, errno.ENXIO):
        sys.exit(41)
    raise
try:
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        sys.exit(41)
    os.fchmod(fd, 0o644)
finally:
    os.close(fd)
"""


def midpoint_frames(source, repair):
    for base, layer in zip_longest(frames(source), frames(repair)):
        if base is None or layer is None or base.shape != layer.shape:
            yield None
            return
        # At half strength the published signed correction is exactly layer - 128.
        yield np.clip(base.astype(np.int16) + layer.astype(np.int16) - 128, 0, 255)


def replay_check(root, submission, candidate):
    materials=root/'environment/materials'
    project=json.loads((submission/'project.json').read_text(encoding='utf-8-sig'))
    source=(materials/project['input']).resolve()
    if not source.is_relative_to(materials.resolve()) or not source.is_file():
        raise RuntimeError('Missing organizer reconstruction input')
    with tempfile.TemporaryDirectory(prefix='restore-replay-') as work:
        new=Path(work)
        package=new/'submission'
        package.mkdir()
        if candidate:
            # The isolated image runs as a non-root UID distinct from the host.
            # Only this disposable output bind mount is writable by that UID.
            if not shutil.which('docker'):
                raise RuntimeError('Docker replay runner unavailable')
            shutil.copytree(submission,package,dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns('restored.mkv','restored_av.mp4','preview.mp4'))
            command=['docker','run','--rm','--pull=never','--network=none','--read-only',
                     '--cap-drop=ALL','--security-opt=no-new-privileges','--workdir=/tmp',
                     '--memory=4g','--cpus=2','--pids-limit=128','--tmpfs=/tmp:size=512m',
                     '--mount',f'type=bind,src={package},dst=/submission,readonly',
                     '--mount',f'type=bind,src={source},dst=/source.mkv,readonly',
            ]
            runner=[
                     'omniale:v1.0','python3','-c',CANDIDATE_RUNNER,'/submission/replay.py',
                     '--input','/source.mkv','--repair','/submission/repair.mkv']
            result_path='/output/replay.mkv'
        else:
            script=materials/'replay.py'
            shutil.copy2(submission/'repair.mkv',package/'repair.mkv')
            command=[sys.executable,str(script),'--input',str(source),
                     '--repair',str(package/'repair.mkv')]

        for strength, expected in ((1, submission/'restored.mkv'), (0, source), (0.5, None)):
            # Strengths share no writable state, even if the script leaves extra files.
            output=new/f'output-{strength}'
            output.mkdir()
            result=output/'replay.mkv'
            if candidate:
                output.chmod(0o777)
                run=[*command,'--mount',f'type=bind,src={output},dst=/output',*runner]
            else:
                run=command
                result_path=str(result)
            proc=subprocess.run([*run,'--out',result_path,'--strength',str(strength)],
                                cwd=new,capture_output=True,text=True,errors='replace',timeout=180)
            if proc.returncode:
                if candidate and proc.returncode in (40, 41):
                    reason = 'script failed' if proc.returncode == 40 else 'missing or invalid output'
                    return False, f'Replay {reason} at strength {strength} (runner {proc.returncode})'
                # An unclassified runner exit is not evidence against the submission.
                raise RuntimeError(f'Replay infrastructure failure at strength {strength} (exit {proc.returncode})')
            if not result.is_file() or result.is_symlink():
                raise RuntimeError(f'Validated replay output unavailable at strength {strength}')
            try:
                streams=probe(result)['streams']
                videos=[v for v in streams if v['codec_type']=='video']
                if len(videos)!=1 or any(v['codec_type']=='audio' for v in streams):
                    raise ValueError('expected a single silent video')
                video=videos[0]
                if ((video['codec_name'],video['width'],video['height'],video['avg_frame_rate']) != ('ffv1',640,338,'24/1')
                        or video['pix_fmt'] not in ('bgr0','bgra','rgb24','bgr24','gbrp')):
                    raise ValueError('expected FFV1 RGB8 at 640x338/24')
            except (KeyError,ValueError,subprocess.CalledProcessError):
                return False, f'Replay format mismatch at strength {strength}'
            count=0
            expected_frames = (midpoint_frames(source, submission/'repair.mkv') if expected is None
                               else frames(expected))
            for actual, target in zip_longest(frames(result), expected_frames):
                if actual is None or target is None or actual.shape!=target.shape:
                    return False, f'Replay frame mismatch at strength {strength}'
                if np.max(np.abs(actual.astype(np.int16)-target)) > (1 if strength else 0):
                    return False, f'Replay pixel mismatch at strength {strength}'
                count+=1
            if count!=624:
                return False, 'Expected 624 replayed frames'
    return True, 'Isolated replay matches strength 0, 0.5 and 1'

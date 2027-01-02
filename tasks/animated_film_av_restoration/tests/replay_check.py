"""Execute the portable reconstruction and compare its decoded result."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from itertools import zip_longest
import shutil

import numpy as np
from media import frames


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
        output=new/'output'
        output.mkdir()
        if candidate:
            if not shutil.which('docker'):
                raise RuntimeError('Docker replay runner unavailable')
            script=submission/'replay.py'
            shutil.copytree(submission,package,dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns('restored.mkv','restored_av.mp4','preview.mp4'))
            command=['docker','run','--rm','--pull=never','--network=none','--read-only',
                     '--cap-drop=ALL','--security-opt=no-new-privileges','--workdir=/tmp',
                     '--memory=4g','--cpus=2','--pids-limit=128','--tmpfs=/tmp:size=512m',
                     '--mount',f'type=bind,src={package},dst=/submission,readonly',
                     '--mount',f'type=bind,src={source},dst=/source.mkv,readonly',
                     '--mount',f'type=bind,src={output},dst=/output',
                     'omniale:v1.0','python3','/submission/replay.py',
                     '--input','/source.mkv','--repair','/submission/repair.mkv']
            result_path='/output/replay.mkv'
        else:
            script=materials/'replay.py'
            shutil.copy2(submission/'repair.mkv',package/'repair.mkv')
            command=[sys.executable,str(script),'--input',str(source),
                     '--repair',str(package/'repair.mkv')]
            result_path=str(output/'replay.mkv')
        for strength, expected in ((1,submission/'restored.mkv'),(0,source)):
            result=output/'replay.mkv'
            result.unlink(missing_ok=True)
            proc=subprocess.run([*command,'--out',result_path,'--strength',str(strength)],
                                cwd=new,capture_output=True,text=True,timeout=180)
            if proc.returncode==125 and candidate:
                raise RuntimeError('Container replay failed to start: '+proc.stderr[-300:])
            if proc.returncode or not result.is_file() or result.is_symlink():
                return False, f'Replay failed at strength {strength}'
            count=0
            for actual,target in zip_longest(frames(result),frames(expected)):
                if actual is None or target is None or actual.shape!=target.shape:
                    return False, f'Replay frame mismatch at strength {strength}'
                if np.max(np.abs(actual.astype(np.int16)-target)) > (1 if strength else 0):
                    return False, f'Replay pixel mismatch at strength {strength}'
                count+=1
            if count!=624:
                return False, 'Expected 624 replayed frames'
    return True, 'Isolated replay matches the strength endpoints'

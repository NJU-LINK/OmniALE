"""Replay candidate commands with fresh output, separate from the evaluator process."""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


def replay(submission, materials, omitted, verify):
    if not shutil.which('docker'):
        raise RuntimeError('Docker is unavailable for isolated submission rebuild')
    manifest=json.loads((submission/'rebuild.json').read_text(encoding='utf-8-sig'))
    with tempfile.TemporaryDirectory(prefix='offline-rebuild-') as work:
        root=Path(work)
        package=root/'submission'
        output=root/'output'
        shutil.copytree(submission,package,ignore=shutil.ignore_patterns(*omitted))
        output.mkdir()
        replacements={'{python}':'python3','{input}':'/workspace/materials/input',
                      '{submission}':'/submission','{output}':'/rebuild'}
        argv=[]
        for value in manifest['argv']:
            for key,substitute in replacements.items():
                value=value.replace(key,substitute)
            argv.append(value)
        command=['docker','run','--rm','--pull=never','--network=none','--read-only',
                 '--cap-drop=ALL','--security-opt=no-new-privileges','--workdir=/submission',
                 '--user',f'{os.getuid()}:{os.getgid()}',
                 '--memory=8g','--cpus=4','--pids-limit=256','--tmpfs=/tmp:size=1g']
        for local,dest,options in ((package,'/submission',''),(output,'/rebuild',''),
                                   (materials,'/workspace/materials',',readonly')):
            command.extend(['--mount',f'type=bind,src={local},dst={dest}'+options])
        process=subprocess.run([*command,'omniale:v1.0',*argv],capture_output=True,text=True,timeout=420)
        if process.returncode==125:
            raise RuntimeError('Rebuild container could not start: '+process.stderr[-300:])
        if process.returncode:
            return False,'Rebuild command failed: '+process.stderr[-300:]
        return verify(output)


def matching_picture(candidate, reference, minimum_correlation=.99):
    import numpy as np
    def frames(path):
        raw=subprocess.check_output(['ffmpeg','-nostdin','-v','error','-threads','1','-i',str(path),
            '-map','0:v:0','-an','-vf','scale=160:90,format=gray','-f','rawvideo','-threads','1','-'],
            timeout=160)
        return np.frombuffer(raw,np.uint8).reshape(-1,90,160)
    a,b=frames(candidate),frames(reference)
    if a.shape!=b.shape or not len(a):
        return False
    a,b=a.astype(np.float32),b.astype(np.float32)
    return float(np.corrcoef(a.ravel(),b.ravel())[0,1])>=minimum_correlation

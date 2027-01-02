"""One native replay stage in a fresh temporary copy inside the verifier."""
import os
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from common import write
from settings import TESTS


def render(kind, submission, target, spec, timeout=5400):
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=kind + '-', dir=target.parent) as tmp:
        from pathlib import Path
        job = Path(tmp)
        shutil.copytree(submission, job / 'submission')
        write(job / 'spec.json', spec)
        write(job / 'request.json', {'kind': kind, 'timeout': timeout})
        renderer = TESTS / 'renderer'
        env = {k: v for k, v in os.environ.items() if not k.startswith('OMNIALE_JUDGE')}
        env['PYTHONPATH'] = os.pathsep.join(map(str, (renderer, TESTS / 'scoring', TESTS / 'scoring/metrics')))
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        with target.with_suffix('.log').open('w', encoding='utf-8') as log:
            process = subprocess.run([sys.executable, '-B', str(renderer / 'stage.py'), str(job)],
                                     env=env, cwd=job, stdout=log, stderr=subprocess.STDOUT, timeout=timeout + 30)
        native_log = job / 'render.log'
        if native_log.is_file():
            shutil.copyfile(native_log, target.with_suffix('.native.log'))
        if (job / 'output').is_dir():
            shutil.move(str(job / 'output'), target)
        if process.returncode or not target.is_dir():
            raise RuntimeError(f'{kind} did not produce usable measurements. See {target.name}.log and its native log.')

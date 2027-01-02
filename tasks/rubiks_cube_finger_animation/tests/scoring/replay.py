"""One native replay stage in a fresh temporary copy inside the verifier."""
import os
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from common import write
from settings import TESTS


def stage_command(renderer, job, env):
    command = [sys.executable, '-B', str(renderer / 'stage.py'), str(job)]
    # Shotcut 24.08 checks for a display before Qt's offscreen plugin runs.
    # Share a private display across all exports in this stage, including
    # the independent subtitle baselines. Workbench also needs a display.
    if not (env.get('DISPLAY') or env.get('WAYLAND_DISPLAY')):
        xvfb = shutil.which('xvfb-run')
        if xvfb:
            return [xvfb, '-a', *command]
    return command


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
            process = subprocess.run(stage_command(renderer, job, env),
                                     env=env, cwd=job, stdout=log, stderr=subprocess.STDOUT, timeout=timeout + 30)
        native_log = job / 'render.log'
        if native_log.is_file():
            shutil.copyfile(native_log, target.with_suffix('.native.log'))
        if process.returncode or not (job / 'output').is_dir():
            raise RuntimeError(f'{kind} did not produce usable measurements. See {target.name}.log and its native log.')
        shutil.move(str(job / 'output'), target)

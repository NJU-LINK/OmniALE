"""Prepare submission-specific evidence in the verifier's private output directory."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


class EvidenceUnavailable(ValueError):
    """Evidence could not be acquired due to a verifier dependency."""


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + '\n', encoding='utf8')


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def run(argv, log, timeout=900):
    try:
        with log.open('wb') as stream:
            subprocess.run([str(x) for x in argv], stdin=subprocess.DEVNULL, stdout=stream,
                           stderr=subprocess.STDOUT, check=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        raise EvidenceUnavailable(f'{log.stem} could not complete. See {log.name}.') from exc


def prepare_evidence(mode, task, submission, materials, out):
    if mode == 'website':
        from website_verifier import prepare_website
        return prepare_website(task, submission, materials, out)
    if mode == 'object':
        from object_sound_verifier import prepare_object
        return prepare_object(task, submission, materials, out)
    picture = {'action_scene_foley': 'input/picture_v1.mp4', 'nature_scene_foley': 'media/picture_v1.mp4'}
    if mode == 'foley' and not (materials / picture[task.name]).is_file():
        raise EvidenceUnavailable(f'Provide --materials containing {picture[task.name]}.')
    docker = shutil.which('docker')
    if docker is None:
        raise EvidenceUnavailable('Install Docker and load the OmniALE REAPER verifier image.')
    image = os.environ.get('OMNIALE_REAPER_IMAGE', 'omniale:v1.0')
    reference = task / 'tests/ground_truth'
    script = Path(__file__).with_name('reaper_replay.py')
    mounts = [(submission, '/relocated/submission', True), (out, '/evidence', False),
              (script, '/opt/reaper_replay.py', True),
              (script.with_name('aac_replay.py'), '/opt/aac_replay.py', True)]
    if mode == 'foley':
        mounts += [(materials, '/materials', True), (reference, '/reference', True)]
    argv = [docker, 'run', '--rm', '--network', 'none', '--cpus', '2', '--memory', '4g',
            '-e', 'OPENBLAS_NUM_THREADS=2', '-e', 'OMP_NUM_THREADS=2']
    if hasattr(os, 'getuid'):
        argv += ['--user', f'{os.getuid()}:{os.getgid()}', '-e', 'HOME=/tmp']
    for host, target, readonly in mounts:
        argv += ['--mount', f'type=bind,source={host},target={target}' + (',readonly' if readonly else '')]
    run([*argv, '--entrypoint', 'python', image, '/opt/reaper_replay.py', mode, task.name], out / 'reaper.log', 3600)
    gate_name = {'music': 'native-replay.json', 'voice': 'engineering.json', 'foley': 'replay-gate.json'}[mode]
    gate = read(out / gate_name)
    if gate['pass'] is False:
        return False
    if mode == 'music':
        return True
    if mode == 'voice':
        from voice_verifier import prepare_listening
        prepare_listening(task, submission, materials, out)
        return True
    tools = task / 'tests/tools'
    measured = out / 'judging-measurements.json'
    # The measure CLI writes stdout, so keep its JSON separate from diagnostics.
    with measured.open('wb') as stream, (out / 'measure.stderr.txt').open('wb') as errors:
        subprocess.run([sys.executable, str(tools / 'measure_foley.py'), str(reference / 'oracle.json'),
                        str(out / 'verified-replay'), '--engineering', str(out / 'replay-gate.json')],
                       check=True, stdout=stream, stderr=errors, timeout=300)
    from helium_judge_helpers import review_foley
    review_foley(tools, reference / 'oracle.json', measured, out / 'verified-replay', out / 'listening.json')
    return True

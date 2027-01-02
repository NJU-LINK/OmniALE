"""Release-level checks for credential logging, archive layouts and agent isolation."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_launch_redaction(tmp_path):
    task = 'piano_transcription_and_fingering'
    args = [sys.executable, '-B', str(ROOT / 'environment/run_task.py'), '--task', task,
            '--instruction', str(ROOT / 'tasks' / task / 'instruction.md'),
            '--environment', str(ROOT / 'environment/ENVIRONMENT.md'), '--run-log', str(tmp_path / 'log')]
    subprocess.run([sys.executable, '-B', str(ROOT / 'host/stage_task_materials.py'),
                    str(ROOT / 'tasks' / task), '--out', str(tmp_path / 'materials')], check=True)
    args.extend(['--materials', str(tmp_path / 'materials')])
    for key in ('work', 'output', 'models'):
        (tmp_path / key).mkdir()
        args.extend(['--' + key, str(tmp_path / key)])
    canary = 'dry-run-test-only'
    proc = subprocess.run(args + ['--env', 'API_KEY=' + canary, '--', 'true'], capture_output=True, check=True, text=True)
    assert canary not in proc.stdout + proc.stderr
    assert 'API_KEY=<redacted>' in json.loads(proc.stdout)['docker_argv']
    assert not (tmp_path / 'log').exists() or canary not in (tmp_path / 'log').read_text()
    assert all('/evaluation/' not in arg and '/tests/' not in arg for arg in json.loads(proc.stdout)['docker_argv'])
    cache = tmp_path / 'references'
    (cache / 'tasks' / task / 'tests' / 'ground_truth').mkdir(parents=True)
    (tmp_path / 'trajectories').mkdir()
    for private in (ROOT, ROOT / 'evaluation', ROOT / 'tasks', ROOT / 'tasks' / task / 'tests',
                    tmp_path / 'trajectories', cache, cache / 'tasks'):
        bad = subprocess.run(args + ['--harness-dir', str(private), '--', 'true'], capture_output=True, text=True)
        assert bad.returncode and 'Host-only path' in bad.stderr
    (tmp_path / 'materials/extra.json').write_text('{}')
    extra = subprocess.run(args + ['--', 'true'], capture_output=True, text=True)
    assert extra.returncode and 'Materials differ' in extra.stderr


@pytest.mark.parametrize('layout', ['clip', 'environment/materials/clip', 'stage2_release/clip'])
def test_staging_layout(tmp_path, layout):
    task = tmp_path / 'task'
    task.mkdir()
    cache = tmp_path / 'cache'
    target = cache / layout
    target.parent.mkdir(parents=True)
    target.write_bytes(b'sample')
    row = dict(path='clip', package_path=layout, bytes=6, sha256=hashlib.sha256(b'sample').hexdigest())
    manifest = task / 'materials.json'
    manifest.write_text(json.dumps({'files': [row]}))
    cmd = [sys.executable, '-B', str(ROOT / 'host/stage_task_materials.py'), str(task), '--cache', str(cache), '--out']
    subprocess.run(cmd + [str(tmp_path / 'out')], check=True)
    assert (tmp_path / 'out/clip').read_bytes() == b'sample'
    target.write_bytes(b'broken')
    assert subprocess.run(cmd + [str(tmp_path / 'out2')], capture_output=True).returncode != 0
    assert not (tmp_path / 'out2').exists()


def test_unsafe_package_path(tmp_path):
    task = tmp_path / 'task'
    cache = tmp_path / 'cache'
    task.mkdir()
    cache.mkdir()
    (tmp_path / 'secret').write_bytes(b'sample')
    row = dict(path='clip', package_path='../secret', bytes=6, sha256=hashlib.sha256(b'sample').hexdigest())
    (task / 'materials.json').write_text(json.dumps({'files': [row]}))
    cmd = [sys.executable, '-B', str(ROOT / 'host/stage_task_materials.py'), str(task), '--cache', str(cache), '--out', str(tmp_path / 'out')]
    assert subprocess.run(cmd, capture_output=True).returncode != 0
    assert not (tmp_path / 'out').exists()

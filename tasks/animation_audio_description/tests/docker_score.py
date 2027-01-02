"""Run Sprite scoring in Docker without exposing the daemon to submitted code."""
import argparse
import json
import os
import shutil
from pathlib import Path
import subprocess
import tempfile

from playback_receipt import automatic, binding, external
from rebuild_delivery import replay
from sprite_objective import MASTERS

TASK = Path(__file__).resolve().parents[1]
IMAGE = 'omniale:v1.0'


def staged_task():
    folder = Path(tempfile.mkdtemp(prefix='sprite-task-'))
    target = folder/TASK.name
    shutil.copytree(TASK, target)
    overlay = TASK.parents[2]/'overlay/tasks'/TASK.name/'environment/materials'
    if overlay.is_dir():
        shutil.copytree(overlay, target/'environment/materials', dirs_exist_ok=True)
    return folder, target


def run(args):
    sub = args.submission.resolve()
    files = [(args.playback_receipt, 'playback.json', '--playback-receipt'),
             (args.playback_key_file, 'playback.key', '--playback-key-file'),
             (args.content_review, 'review.json', '--content-review')]
    for path, _, _ in files:
        if path:
            external(path, sub)

    stage, task_root = staged_task()
    try:
        def score(mode, regenerated=None):
            with tempfile.TemporaryDirectory(prefix='sprite-grade-') as tmp:
                # Keep the repository/tasks/<id> depth used by host_preflight's overlay lookup.
                root = '/repo/tasks/' + task_root.name
                command = ['docker', 'run', '--rm', '--pull=never', '--network=none',
                           '--user', f'{os.getuid()}:{os.getgid()}', '--read-only',
                           '--cap-drop=ALL', '--security-opt=no-new-privileges',
                           '--memory=8g', '--cpus=4', '--pids-limit=256',
                           '--tmpfs=/tmp:size=1g',
                           '-e', 'OPENBLAS_NUM_THREADS=1', '-e', 'OMP_NUM_THREADS=1',
                           '-e', 'OMNIALE_SPRITE_REBUILD=' + mode]
                def mount(src, dest, options=',readonly'):
                    command.extend(['--mount', f'type=bind,src={src},dst={dest}'+options])
                mount(task_root, root)
                mount(sub, '/candidate')
                mount(tmp, '/report', '')
                if regenerated:
                    mount(regenerated, '/regenerated')
                opts = ['--preflight-only'] if mode == 'preflight' or args.preflight_only else []
                for path, name, flag in files:
                    if mode != 'preflight' and path and path.is_file():
                        dest = '/evidence/' + name
                        mount(path.resolve(), dest)
                        opts.extend([flag, dest])
                subprocess.run([*command, '--entrypoint', 'python', IMAGE, '-B',
                                root + '/tests/evaluator.py', '/candidate', *opts,
                                '--output', '/report/result.json'],
                               capture_output=True, check=True, timeout=900)
                return json.loads((Path(tmp)/'result.json').read_bytes())

        first = score('preflight')
        if first['status'] != 'pending_evidence_incomplete':
            return first
        items = first['objective_metrics'].get('sprite_objective', {})
        if '20-Q-rebuild' not in items:
            raise ValueError('Initial Sprite report lacks the rebuild measurement')
        snapshot = binding(sub)
        with automatic(sub, args.playback_receipt, args.playback_key_file) as (receipt, key):
            files[:2] = [(receipt, 'playback.json', '--playback-receipt'),
                         (key, 'playback.key', '--playback-key-file')]
            final = replay(sub, task_root/'environment/materials', MASTERS,
                           lambda output: score('verify', output))
            if isinstance(final, tuple):
                final = score('failed')
        if binding(sub) != snapshot:
            raise ValueError('Submission changed during isolated rebuild')
        return final
    finally:
        shutil.rmtree(stage, ignore_errors=True)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('submission', type=Path)
    cli.add_argument('--output', type=Path, required=True)
    cli.add_argument('--playback-receipt', type=Path, default=os.getenv('OMNIALE_SPRITE_RECEIPT'))
    cli.add_argument('--playback-key-file', type=Path, default=os.getenv('OMNIALE_SPRITE_KEY_FILE'))
    review = cli.add_mutually_exclusive_group()
    review.add_argument('--content-review', type=Path)
    review.add_argument('--preflight-only', action='store_true')
    args = cli.parse_args()
    out = external(args.output, args.submission)
    for path in (args.playback_key_file, args.playback_receipt, args.content_review):
        if path and out == path.resolve():
            cli.error('Output would replace an input')
    try:
        result = run(args)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        result = dict(task_id=TASK.name, score=None, passed=None, status='infrastructure_error',
                      error=str(exc)[:1000])
    result.update(validation_only=not (result.get('status') == 'completed' and
        result.get('review_protocol', {}).get('receipt_metadata', {}).get('validation_only') is False),
        formal_eligible=False, passed=None)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+'\n',
                   encoding='utf8')
    print(json.dumps({k: result.get(k) for k in ('task_id', 'status', 'score')}))

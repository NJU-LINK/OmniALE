"""Linux host dispatcher. Only the replay process runs in the disposable container."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

TASK = Path(__file__).resolve().parents[2]
STARTER = TASK / 'environment/materials/starter'
IMAGE = 'omniale:v1.0'


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1048576), b''):
            h.update(block)
    return h.hexdigest()


def seal(root):
    records = []
    for p in sorted(root.rglob('*')):
        if p.is_symlink() or not (p.is_file() or p.is_dir()):
            raise ValueError('Not a regular submission tree')
        records.append((p.relative_to(root).as_posix(), digest(p) if p.is_file() else None))
    return hashlib.sha256(json.dumps(records, separators=(',', ':')).encode()).hexdigest()


def config():
    chrome = Path(os.environ.get('OMNIALE_CHROME_PATH', '/opt/omniale/media-browser/chrome')).resolve(strict=True)
    modules = Path(os.environ.get('OMNIALE_REMOTION_MODULES', '/opt/remotion-runtime/node_modules')).resolve(strict=True)
    if chrome.parent == Path('/') or not (chrome.parent/'icudtl.dat').is_file():
        raise RuntimeError('Use the standalone Chrome for Testing distribution directory')
    if not chrome.is_file() or not (modules / 'remotion/package.json').is_file():
        raise RuntimeError('Missing Chrome or Remotion installation')
    image = subprocess.check_output(['docker', 'image', 'inspect', '--format', '{{.Id}}', IMAGE], text=True, timeout=30).strip()
    return dict(chrome=chrome, modules=modules, image=image, mode='docker-swiftshader')


def setup(work):
    work.mkdir(parents=True, exist_ok=True)
    (work / 'results').mkdir(exist_ok=True)
    return work


def docker(c, command, mounts, cwd, timeout, env=None):
    # The host UID owns the scratch files. Never run a replay as container root.
    uid = os.getuid() or 10001
    gid = os.getgid() or 10001
    name = 'sightline-' + uuid.uuid4().hex
    args = ['docker', 'run', '--rm', '--init', '--name', name, '--network', 'none',
            '--cap-drop=ALL', '--security-opt=no-new-privileges', '--read-only',
            '--user', f'{uid}:{gid}', '--pids-limit=512', '--shm-size=2g',
            '--memory=12g', '--cpus=6', '--tmpfs', '/tmp:rw,exec,nosuid,nodev,size=4g,mode=1777',
            '--workdir', cwd, '--env', 'HOME=/tmp', '--env', 'PYTHONDONTWRITEBYTECODE=1',
            '--env', 'OPENBLAS_NUM_THREADS=1', '--env', 'OMP_NUM_THREADS=1']
    for key, value in (env or {}).items():
        args.extend(['--env', f'{key}={value}'])
    for source, target, writable in mounts:
        path = source.resolve(strict=True)
        if ',' in str(path) or ',' in target:
            raise ValueError('Comma in Docker mount path')
        if writable and not os.getuid():
            os.chown(path, uid, gid)
        opts = '' if writable else ',readonly'
        args.extend(['--mount', f'type=bind,src={path},dst={target}{opts}'])
    args.extend(['--entrypoint', command[0], c['image'], *command[1:]])
    start = time.monotonic()
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        try:
            result = subprocess.run(args, stdout=stdout, stderr=stderr, timeout=timeout)
        except BaseException:
            subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=30)
            raise
        def tail(stream):
            stream.seek(max(0, stream.tell() - 8000))
            return stream.read().decode(errors='replace')
        receipt = dict(returncode=result.returncode, stdout=tail(stdout), stderr=tail(stderr),
                       seconds=time.monotonic()-start, image=c['image'], uid=uid,
                       network='none', source_read_only=True)
    if result.returncode in (125, 126, 127, 137, 143) or result.returncode < 0:
        raise RuntimeError(f'Replay container failed: {receipt}')
    for path, _, writable in mounts:
        if writable:
            seal(path)  # Reject links and non-regular files before reading any evidence.
    return receipt


def run(c, source, work, command, timeout=180):
    setup(work)
    mounts = [(source/'audio', '/workspace/output/audio', False), (work/'results', '/workspace/work/results', True)]
    if (work/'events.json').exists():
        mounts.append((work/'events.json', '/workspace/work/events.json', False))
    return docker(c, command, mounts, '/workspace/output', timeout)


def browser_mounts(c):
    return [(c['chrome'].parent, '/opt/browser', False),
            (c['modules'], '/opt/remotion-runtime/node_modules', False)]


def preflight(c):
    script = Path(__file__).with_name('preflight.py')
    mounts = browser_mounts(c) + [(script, '/probe.py', False), (STARTER/'package.json', '/manifest.json', False)]
    return docker(c, ['python3', '/probe.py', '/opt/browser/' + c['chrome'].name], mounts, '/tmp', 90)


def visual(c, source, work):
    tests = work/'native-tests'
    logs = work/'native-results'
    shutil.copytree(TASK/'tests/visual_native', tests, ignore=shutil.ignore_patterns('__pycache__'))
    truth = TASK/'tests/ground_truth'
    shutil.copytree(truth/'visual_reference', tests/'reference')
    shutil.copytree(truth/'visual', tests/'hidden')
    env = dict(os.environ, SIGHTLINE_ADAPTER=str(Path(__file__).parent),
               SIGHTLINE_IMAGE=c['image'], OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1')
    start = time.monotonic()
    proc = subprocess.run([sys.executable, '-B', str(tests/'motion_entry.py'), '--submission', str(source),
                           '--report-dir', str(logs)], cwd=work, env=env, capture_output=True, text=True, timeout=21720)
    motion = json.loads((logs/'motion-result.json').read_text())
    if proc.returncode or motion['status'] not in ('valid', 'invalid_submission'):
        raise RuntimeError(f"Visual evaluation failed: {motion.get('reason') or motion.get('code')} {proc.stderr[-1000:]}")
    return logs, dict(image=c['image'], seconds=time.monotonic()-start, execution_id=motion['execution_id'])

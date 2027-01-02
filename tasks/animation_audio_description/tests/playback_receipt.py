"""Independent, organizer-signed browser measurement for Sprite."""
import argparse
from contextlib import contextmanager
import subprocess
import sys
import hashlib
import hmac
import json
import os
from pathlib import Path
import tempfile

TESTS = Path(__file__).resolve().parent
PROTOCOL = 'sprite-playback-v2'


def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def binding(sub, task=None):
    task = TESTS.parent if task is None else Path(task)
    criterion, rules = {
        'animation_audio_description': ('20-Q-toggle', 'objective_items.json'),
        'card_trick_audio_description': ('10-Q-toggle', 'checklist.json'),
    }[task.name]
    if sub.is_symlink() or not sub.is_dir():
        raise ValueError('Expected a sealed submission directory')
    files = {}
    for path in sorted(sub.rglob('*')):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError('Unexpected non-regular submission entry')
        if path.is_file():
            files[path.relative_to(sub).as_posix()] = sha(path)
    return dict(task_id=task.name, protocol=PROTOCOL,
                criterion=criterion, submission_sha256=hashlib.sha256(canonical(files)).hexdigest(),
                probe_sha256=sha(TESTS/'sprite_playback.py'),
                observer_sha256=sha(TESTS/'audio_observer.js'),
                comparison_sha256=sha(TESTS/'playback_audio.js'),
                objective_sha256=sha(task/'tests/judge_prompts'/rules))


def external(path, sub):
    if path.is_symlink() or path.resolve().is_relative_to(sub.resolve()):
        raise ValueError('Organizer files must be outside the submission')
    return path.resolve()


def signature(data, key, sub):
    secret = external(key, sub).read_bytes()
    if len(secret) != 32:
        raise ValueError('Expected a dedicated 32-byte raw playback key')
    return hmac.digest(secret, canonical(data), 'sha256').hex()


@contextmanager
def automatic(sub, receipt=None, key=None):
    """Use an explicitly supplied pair or measure once in a private workspace."""
    if receipt is not None or key is not None:
        if receipt is None or key is None:
            raise ValueError('Supply both organizer playback files or neither')
        # Never silently replace missing or stale explicit evidence.
        if not external(receipt, sub).is_file() or not external(key, sub).is_file():
            raise ValueError('Missing organizer playback files')
        yield receipt, key
        return
    row = measure_toggle(TESTS.parent, sub)
    if row['value'] is None and row['evidence'].startswith('Browser environment:'):
        raise RuntimeError(row['evidence'][:300])
    with tempfile.TemporaryDirectory(prefix='sprite-receipt-') as tmp:
        folder = external(Path(tmp), sub)
        key, receipt = folder/'local.key', folder/'measurement.json'
        key.write_bytes(os.urandom(32))
        seal(sub, receipt, key, row['binding'], row['value'], row['evidence'])
        yield receipt, key


def measure_toggle(task, sub):
    before = binding(sub, task)
    with tempfile.TemporaryDirectory(prefix='sprite-browser-') as tmp:
        folder = external(Path(tmp), sub)
        # The sandboxed worker receives no judge settings, signing files or tests/GT
        # through the browser origin. Generate a run-local key only after it exits.
        env = {k: os.environ[k] for k in (
            'PATH', 'HOME', 'LANG', 'LC_ALL', 'LD_LIBRARY_PATH', 'PLAYWRIGHT_BROWSERS_PATH',
            'OMNIALE_SPRITE_CHROMIUM', 'OMNIALE_CHROME_PATH',
            'SYSTEMROOT', 'WINDIR', 'USERPROFILE', 'LOCALAPPDATA') if k in os.environ}
        env.update(TMPDIR=tmp, TMP=tmp, TEMP=tmp, XDG_CACHE_HOME=tmp, XDG_CONFIG_HOME=tmp)
        run = subprocess.run([sys.executable, '-B', str(TESTS/'sprite_playback.py'), str(sub.resolve())],
                             cwd=tmp, env=env, capture_output=True, timeout=90, check=False)
        if run.returncode:
            raise RuntimeError('Playback worker failed before a measurement was available')
        row = json.loads(run.stdout)
        if (not isinstance(row, dict) or set(row) != {'value', 'evidence'}
                or (row['value'] is not None and type(row['value']) is not bool)
                or not isinstance(row['evidence'], str) or not row['evidence'].strip()):
            raise ValueError('Invalid playback worker response')
        if binding(sub, task) != before:
            raise ValueError('Submission or probe changed during playback')
        return dict(row, binding=before)


def produce(sub, output, key):
    from sprite_playback import measure_playback

    output = external(output, sub)
    if output == external(key, sub):
        raise ValueError('Key and output must be different')
    before = binding(sub)
    try:
        cues = json.loads((sub/'ad_plan.json').read_text(encoding='utf-8-sig'))['cues']
        value, evidence = measure_playback(sub, cues)
    except Exception as exc:
        # Browser or media unavailable is never a negative observation.
        value, evidence = None, 'Browser measurement unavailable: ' + type(exc).__name__
    return seal(sub, output, key, before, value, evidence)


def seal(sub, output, key, before, value, evidence):
    if before != binding(sub):
        raise ValueError('Submission changed during playback')
    data = dict(binding=before, value=value, evidence=evidence)
    data['hmac_sha256'] = signature(data, key, sub)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as f:
        f.write(canonical(data) + b'\n')
    os.replace(f.name, output)
    return value


def verify(sub, receipt, key, expected):
    raw = external(receipt, sub).read_bytes()
    obj = json.loads(raw)
    if not isinstance(obj, dict) or set(obj) != {'binding', 'value', 'evidence', 'hmac_sha256'}:
        raise ValueError('Invalid playback receipt schema')
    tag = obj.pop('hmac_sha256')
    if not isinstance(tag, str) or not hmac.compare_digest(signature(obj, key, sub), tag):
        raise ValueError('Playback signature mismatch')
    if obj['binding'] != expected or binding(sub) != expected:
        raise ValueError('Stale playback receipt or changed submission')
    if not isinstance(obj['evidence'], str) or not obj['evidence'].strip():
        raise ValueError('No playback evidence')
    if obj['value'] is not None and type(obj['value']) is not bool:
        raise ValueError('Invalid playback observation')
    return dict(value=obj['value'], evidence=obj['evidence'], binding=expected,
                receipt_sha256=hashlib.sha256(raw).hexdigest())


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('submission', type=Path)
    cli.add_argument('--output', required=True, type=Path)
    cli.add_argument('--key-file', required=True, type=Path)
    args = cli.parse_args()
    value = produce(args.submission, args.output, args.key_file)
    print(json.dumps({'criterion': '20-Q-toggle', 'value': value}))

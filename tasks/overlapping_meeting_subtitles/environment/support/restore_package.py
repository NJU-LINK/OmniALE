"""Restore verified inputs and optional evaluator media before the timed run.

Use one --from-package per extracted task cache. Each cache contains paths
relative to the task root, e.g. environment/materials/input/video.mp4 or
 tests/ground_truth/example.wav. Missing or stale regular files are replaced
only after the source and staged copy both match the frozen manifest.
"""
from pathlib import Path, PurePosixPath, PureWindowsPath
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def safe(root, relative):
    root = Path(root).resolve(strict=True)
    if not isinstance(relative, str) or not relative or "\\" in relative:
        raise ValueError('Invalid relative resource path')
    pure = PurePosixPath(relative)
    if pure.is_absolute() or PureWindowsPath(relative).drive or any(x in ('..', '.') for x in relative.split('/')):
        raise ValueError('Unsafe resource path: ' + relative)
    result = root.joinpath(*pure.parts)
    current = root
    for component in pure.parts:
        current = current / component
        if current.is_symlink():
            raise ValueError('Symlink resource path: ' + relative)
    if not result.resolve().is_relative_to(root):
        raise ValueError('Escaping resource path: ' + relative)
    return result


def valid(path, item):
    return path.is_file() and not path.is_symlink() and path.stat().st_size == item['bytes'] and sha(path) == item['sha256']


def restore_files(root, files, caches=()):
    copied, errors, seen = [], [], {}
    for item in files:
        relative = item['path']
        if not isinstance(item.get('bytes'), int) or item['bytes'] < 0 or not re.fullmatch('[0-9a-f]{64}', item.get('sha256', '')):
            raise ValueError('Invalid frozen manifest entry: ' + relative)
        identity = (item['bytes'], item['sha256'])
        if relative in seen:
            if seen[relative] != identity:
                raise ValueError('Conflicting manifest entry: ' + relative)
            continue
        seen[relative] = identity
        dst = safe(root, relative)
        if valid(dst, item):
            continue
        if dst.exists() and not dst.is_file():
            errors.append({'path': relative, 'reason': 'destination_not_regular_file'})
            continue
        source, bad_sources = None, 0
        for cache in caches:
            candidate = safe(cache, relative)
            if candidate.exists():
                if valid(candidate, item):
                    source = candidate
                    break
                bad_sources += 1
        if source is None:
            errors.append({'path': relative, 'reason': 'cache_version_mismatch' if bad_sources else 'missing_or_version_mismatch'})
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix='.' + dst.name + '.', suffix='.preparing', dir=dst.parent)
        staged = Path(temp_name)
        try:
            with os.fdopen(fd, 'wb') as out, source.open('rb') as inp:
                shutil.copyfileobj(inp, out)
                out.flush()
                os.fsync(out.fileno())
            if not valid(staged, item):
                errors.append({'path': relative, 'reason': 'source_changed_during_copy'})
                continue
            os.chmod(staged, source.stat().st_mode & 0o777)
            staged.replace(dst)
            copied.append(relative)
        finally:
            staged.unlink(missing_ok=True)
    return copied, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--from-package', type=Path, action='append', help='Extracted task cache; repeat for separate input and GT archives')
    mode.add_argument('--verify', action='store_true')
    parser.add_argument('--include-evaluator', action='store_true')
    parser.add_argument('--phase', type=int, choices=[1, 2], default=1)
    args = parser.parse_args()
    try:
        lock = json.loads((ROOT / 'environment/support/materials.lock.json').read_text())
        if args.phase == 2 and str(lock['case_number']).zfill(2) != '07':
            raise ValueError('Phase 2 only exists for case 07')
        files = [{'path': x['package_path'], 'sha256': x['sha256'], 'bytes': x['bytes']} for x in lock['files'] if x.get('phase', 1) <= args.phase]
        if args.include_evaluator:
            files += json.loads((ROOT / 'tests/gt_manifest.json').read_text())['files']
        copied, errors = restore_files(ROOT, files, args.from_package or [])
        from materials_tool import verify
        checked = verify(args.phase, probe=True)
        errors += checked['errors']
        result = {'task_id': lock['task_id'], 'ready': not errors, 'phase': args.phase,
                  'evaluator_resources_checked': args.include_evaluator, 'copied_files': len(copied),
                  'errors': errors, 'model_time_started': False}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result = {'ready': False, 'error': str(exc), 'model_time_started': False}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['ready'] else 2


if __name__ == '__main__':
    sys.exit(main())

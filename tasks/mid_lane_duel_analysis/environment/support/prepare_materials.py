"""Prepare exact task inputs from packaged files and organizer-issued media.

No network access, source re-encoding, evaluator access or existing-output overwrite.
Run on the host, then mount only the completed materials directory read-only.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import tempfile

HERE = Path(__file__).resolve().parent
TASK = HERE.parent.parent
TASK_ID = TASK.name


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def safe_path(root, name):
    if not isinstance(name, str) or not name or '\\' in name or ':' in name:
        raise ValueError('Expected a POSIX relative file path')
    relative = PurePosixPath(name)
    if relative.is_absolute() or any(part in ('', '.', '..') for part in name.split('/')):
        raise ValueError('Unsafe material path: ' + name)
    root = root.resolve()
    target = root.joinpath(*relative.parts)
    if not target.resolve().is_relative_to(root):
        raise ValueError('Material path leaves root')
    for node in [target, *target.parents]:
        if node == root:
            break
        if node.is_symlink() or (hasattr(node, 'is_junction') and node.is_junction()):
            raise ValueError('Linked material paths are not accepted')
    return target


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def verify(path, entry):
    if not path.is_file() or path.stat().st_size != entry['bytes'] or digest(path) != entry['sha256']:
        raise ValueError('Missing material or size/SHA256 mismatch: ' + entry['path'])


def sources(media_dir):
    manifest = read(TASK / 'materials.json')
    if manifest['task_id'] != TASK_ID:
        raise ValueError('Wrong task material manifest')
    entries = manifest['files']
    names = [entry['path'] for entry in entries]
    if len(names) != len(set(names)):
        raise ValueError('Duplicate manifest path')
    packaged = TASK / 'environment/materials'
    rows = []
    for entry in entries:
        source = safe_path(packaged, entry['path'])
        location = 'packaged'
        if not source.is_file():
            if media_dir is None:
                raise ValueError('Supply the organizer media with --media-dir: ' + entry['path'])
            source = safe_path(media_dir, entry['path'])
            location = 'organizer_cache'
        verify(source, entry)
        rows.append((entry, source, location))
    return rows


def stage(rows, output, cache_root):
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise ValueError('Output must be a new directory; existing files are never overwritten')
    resolved = output.resolve()
    protected_roots = [TASK.resolve()]
    if cache_root is not None:
        protected_roots.append(cache_root.resolve())
    for root in protected_roots:
        if resolved.is_relative_to(root) or root.is_relative_to(resolved):
            raise ValueError('Output must be separate from the package and source cache')
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix='.' + output.name + '-', dir=output.parent))
    try:
        for entry, source, _ in rows:
            target = safe_path(temporary, entry['path'])
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            verify(target, entry)
        temporary.rename(output)
    finally:
        if temporary.exists():
            # Only this invocation's fresh sibling temporary directory is removed.
            if temporary.parent.resolve() != output.parent.resolve() or not temporary.name.startswith('.' + output.name + '-'):
                raise RuntimeError('Unexpected temporary directory; refusing cleanup')
            shutil.rmtree(temporary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    media = parser.add_mutually_exclusive_group()
    media.add_argument('--media-dir', type=Path, help='Directory containing organizer-issued files from materials.json')
    media.add_argument('--cache-root', type=Path, help='Legacy cache containing a subdirectory named after this task')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--verify-only', action='store_true', help='Check input existence and exact size/hash; create nothing')
    mode.add_argument('--output', type=Path, help='New directory to mount read-only at /workspace/materials')
    args = parser.parse_args()
    media_dir = args.media_dir if args.cache_root is None else safe_path(args.cache_root, TASK_ID)
    rows = sources(media_dir)
    if args.output:
        stage(rows, args.output, args.cache_root if args.cache_root is not None else media_dir)
    print(json.dumps({'task_id': TASK_ID, 'status': 'verified' if args.verify_only else 'prepared',
        'output': str(args.output.resolve()) if args.output else None,
        'files': [{'path': entry['path'], 'sha256': entry['sha256'], 'bytes': entry['bytes'], 'source': location}
                  for entry, _, location in rows]}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()

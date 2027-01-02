"""Verifier-local file I/O and submission manifests."""
import hashlib
import json
from pathlib import Path
import stat


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def is_link(path):
    info = path.lstat()
    mount_tag = getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', -1)
    return stat.S_ISLNK(info.st_mode) or getattr(info, 'st_reparse_tag', 0) == mount_tag


def manifest(root):
    if is_link(root):
        raise ValueError('Use a direct submission directory.')
    resolved = root.resolve()
    items = {}
    for item in sorted(root.rglob('*')):
        if is_link(item) or not item.resolve().is_relative_to(resolved):
            raise ValueError('Linked submission paths are not allowed.')
        if item.is_file():
            items[item.relative_to(root).as_posix()] = sha(item)
        elif not item.is_dir():
            raise ValueError('Special submission files are not allowed.')
    return items

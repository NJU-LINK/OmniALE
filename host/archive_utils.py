"""Verify and restore a selected subset of host assets."""
from pathlib import Path, PurePosixPath, PureWindowsPath
import hashlib
import os
import tarfile
import tempfile


CHUNK = 8 * 1024 * 1024


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def relative_parts(name):
    if not isinstance(name, str) or not name or "\\" in name:
        raise ValueError("Invalid relative path: " + repr(name))
    parts = name.split("/")
    if PurePosixPath(name).is_absolute() or PureWindowsPath(name).drive or any(x in ("", ".", "..") for x in parts):
        raise ValueError("Unsafe relative path: " + name)
    return parts


def safe_destination(root, name):
    target = root
    for part in relative_parts(name):
        target = target / part
        if target.is_symlink():
            raise ValueError("Symlink destination: " + name)
    if not target.resolve().is_relative_to(root.resolve()):
        raise ValueError("Path escapes cache: " + name)
    return target


def matches(path, item):
    return (not path.is_symlink() and path.is_file()
            and path.stat().st_size == item["bytes"]
            and digest(path) == item["sha256"])


def extract_archive(path, bundle, cache, expected):
    if not matches(path, bundle):
        raise ValueError(f'Missing or damaged archive: {path}')
    active = {tuple(name.split('/')[:2]) for name in expected}
    with tarfile.open(path, "r:*") as archive:
        members, names = archive.getmembers(), set()
        skipped = set()
        # Preflight all members before writing anything from this archive.
        for member in members:
            relative_parts(member.name)
            if member.isdir():
                skipped.add(member.name)
                continue
            if member.name in names or not member.isfile():
                raise ValueError("Duplicate or non-regular tar member: " + member.name)
            names.add(member.name)
            if member.name not in expected:
                if tuple(member.name.split('/')[:2]) in active:
                    raise ValueError('Unlisted member for requested task: ' + member.name)
                skipped.add(member.name)
                continue
            safe_destination(cache, member.name)
            if member.size != expected[member.name]["bytes"]:
                raise ValueError("Unexpected tar member or size: " + member.name)
        if not names.issuperset(expected):
            raise ValueError("Missing archive members: " + repr(sorted(set(expected) - names)[:3]))
        restored = 0
        for member in members:
            if member.name in skipped:
                continue
            dest = safe_destination(cache, member.name)
            identity = expected.get(member.name)
            if identity and matches(dest, identity):
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, temporary = tempfile.mkstemp(prefix="." + dest.name + ".", suffix=".part", dir=dest.parent)
            staged = Path(temporary)
            try:
                sha, size = hashlib.sha256(), 0
                with os.fdopen(fd, "wb") as output, archive.extractfile(member) as source:
                    while block := source.read(CHUNK):
                        output.write(block)
                        size += len(block)
                        sha.update(block)
                if size != member.size or (identity and sha.hexdigest() != identity["sha256"]):
                    raise ValueError("Extracted asset checksum mismatch: " + member.name)
                os.chmod(staged, 0o644)
                staged.replace(dest)
                restored += 1
            finally:
                staged.unlink(missing_ok=True)
    return {"name": path.name, "verified": True, "members": len(members), "extracted": restored, "inactive_members_skipped": len(skipped)}



"""Host and scorer share the same delivery boundary and file fingerprints."""
from hashlib import sha256
from pathlib import Path
import shutil


def digest(path):
    with Path(path).open("rb") as stream:
        h = sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def invalid_files(root):
    if root.is_symlink():
        return ["Linked submission directory"]
    return [str(p.relative_to(root)) for p in sorted(root.rglob("*"))
            if p.is_symlink() or not (p.is_file() or p.is_dir())]


def project_files(submission):
    folder = submission / "project"
    return {str(p.relative_to(folder)): digest(p) for p in sorted(folder.rglob("*")) if p.is_file()}


def stage_project(submission, target, expected):
    shutil.copytree(submission / "project",target / "project",symlinks=True)
    if invalid_files(target):
        raise ValueError("Invalid files in replay project")
    files = project_files(target)
    if files != expected:
        raise ValueError("Staged project differs from delivery")
    return files

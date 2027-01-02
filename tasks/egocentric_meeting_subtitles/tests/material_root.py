"""Resolve organizer materials without copying private media into the repository."""
from pathlib import Path
import shutil
import tempfile


def resolve(task_root):
    task_root = Path(task_root).resolve()
    public = task_root/'environment/materials'
    source = public/'input/source.mp4'
    if source.is_file():
        return public
    overlay = task_root.parents[2]/'overlay/tasks'/task_root.name/'environment/materials'
    if not (overlay/'input/source.mp4').is_file():
        return public
    staged = Path(tempfile.mkdtemp(prefix='omniale-materials-'))
    shutil.copytree(public, staged, dirs_exist_ok=True)
    shutil.copytree(overlay, staged, dirs_exist_ok=True)
    return staged

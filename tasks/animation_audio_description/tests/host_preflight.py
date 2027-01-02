"""Organizer-only checks; failures here must never become candidate zeros."""
import json
import shutil
import subprocess
import os
from pathlib import Path


def check_environment(root, *, require_docker=False):
    root = Path(root).resolve()
    for name in ("ffmpeg", "ffprobe"):
        executable = shutil.which(name)
        if not executable:
            raise RuntimeError("Organizer executable unavailable: " + name)
        subprocess.run([executable, "-version"], check=True, capture_output=True, timeout=15)
    overlay = root.parents[2] / 'overlay/tasks' / root.name / 'environment/materials'
    def organizer_file(name):
        path = root / name
        if path.is_file() and path.stat().st_size:
            return path
        candidate = overlay / name.removeprefix('environment/materials/')
        return candidate if candidate.is_file() and candidate.stat().st_size else path
    manifest = root / "environment/support/materials.lock.json"
    if not manifest.is_file():
        raise RuntimeError("Organizer materials lock unavailable")
    materials = json.loads(manifest.read_text(encoding="utf-8-sig"))
    paths = [item["package_path"] for item in materials["files"]]
    required = root / "tests/required_host_assets.json"
    paths += json.loads(required.read_text(encoding="utf-8"))["files"]
    for name in paths:
        path = organizer_file(name)
        if Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("Invalid organizer asset path: " + name)
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError("Organizer asset unavailable: " + name)
        if path.suffix == ".json":
            json.loads(path.read_text(encoding="utf-8-sig"))
    if require_docker:
        docker = shutil.which("docker")
        if not docker:
            raise RuntimeError("Organizer Docker replay runner unavailable")
        for args in (["info", "--format", "{{.ServerVersion}}"],
                     ["image", "inspect", "omniale:v1.0", "--format", "{{.Id}}"]):
            subprocess.run([docker, *args], check=True, capture_output=True, timeout=20)

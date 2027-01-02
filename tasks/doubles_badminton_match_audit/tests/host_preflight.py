"""Organizer-only checks; failures here must never become candidate zeros."""
import json
import shutil
import subprocess
from pathlib import Path


def check_environment(root, *, require_docker=False):
    root = Path(root).resolve()
    for name in ("ffmpeg", "ffprobe"):
        executable = shutil.which(name)
        if not executable:
            raise RuntimeError("Organizer executable unavailable: " + name)
        subprocess.run([executable, "-version"], check=True, capture_output=True, timeout=15)
    manifest = next((p for p in (
        root / "organizer/materials.lock.json",
        root / "environment/support/materials.lock.json"
    ) if p.is_file()), None)
    if manifest is not None:
        materials = json.loads(manifest.read_text(encoding="utf-8-sig"))
        paths = [item["package_path"] for item in materials["files"]]
    else:
        manifest = root / "environment/materials-manifest.json"
        if not manifest.is_file():
            raise RuntimeError("Organizer materials manifest unavailable")
        materials = json.loads(manifest.read_text(encoding="utf-8-sig"))
        if not isinstance(materials, list):
            raise ValueError("Organizer materials manifest must be a list")
        paths = ["environment/materials/" + item["path"] for item in materials]
    required = root / "tests/required_host_assets.json"
    paths += json.loads(required.read_text(encoding="utf-8"))["files"]
    for name in paths:
        path = root / name
        if Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("Invalid organizer asset path: " + name)
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError("Organizer asset unavailable: " + name)
        if path.suffix == ".json":
            json.loads(path.read_text(encoding="utf-8-sig"))
    check_bindings(root)
    if require_docker:
        docker = shutil.which("docker")
        if not docker:
            raise RuntimeError("Organizer Docker replay runner unavailable")
        for args in (["info", "--format", "{{.ServerVersion}}"],
                     ["image", "inspect", "omniale-video:v1.0", "--format", "{{.Id}}"]):
            subprocess.run([docker, *args], check=True, capture_output=True, timeout=20)


def check_bindings(root):
    """Freeze the issued truth, but use the current release for executable policy."""
    import hashlib
    package = json.loads((root / 'PACKAGE_RECEIPT.json').read_bytes())
    files = {row['path']: row['sha256'] for row in package['files']}
    manifest = 'tests/GT_FREEZE.json'
    data = (root / manifest).read_bytes()
    if hashlib.sha256(data).hexdigest() != files[manifest]:
        raise RuntimeError('Wrong private truth release')
    frozen = json.loads(data)
    if (frozen.get('bound') is not True or frozen.get('task_id') != root.name
            or package['task_id'] != root.name or not frozen['hashes']):
        raise RuntimeError('Unbound media or truth')
    # New transport helpers postdate the immutable private freeze.
    helper = 'tests/sports_batches.py'
    if hashlib.sha256((root / helper).read_bytes()).hexdigest() != files[helper]:
        raise RuntimeError('Binding changed: ' + helper)
    for name, original in frozen['hashes'].items():
        # The private archive also lists historical code, rules and offline
        # calibration examples. Use the current package for code, policy and documentation.
        if name == 'tests/calibration_samples/sampled_av_offline.json':
            continue
        runtime = (name.startswith('tests/') and name.endswith('.py')) or name in {
            'tests/README.md', 'tests/rubric.yaml', 'tests/legacy_rubric.json',
            'tests/required_host_assets.json', 'tests/judge_prompts/protocol.md'}
        expected = files[name]
        if not runtime and original != expected:
            raise RuntimeError('Truth differs from the issued package: ' + name)
        with (root / name).open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
                raise RuntimeError('Binding changed: ' + name)

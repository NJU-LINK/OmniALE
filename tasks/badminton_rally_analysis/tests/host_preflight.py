"""Organizer-only checks; failures here must never become candidate zeros."""
import hashlib
import json
import shutil
import subprocess
from pathlib import Path


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def check_broadcast(source, locked, tests):
    contact = json.loads((tests / 'ground_truth/contact.reviewed.json').read_bytes())
    audio = json.loads((tests / 'ground_truth/audio_events.reviewed.json').read_bytes())
    for reference in (contact, audio):
        allowed = {'reviewed', 'aligned_reviewed'} if reference is contact else {'reviewed'}
        if reference.get('status') not in allowed or reference.get('source_sha256') != locked['sha256']:
            raise RuntimeError('Organizer reference is not bound to the locked broadcast')
    if audio.get('window_s') != [2520, 2580] or not audio.get('events'):
        raise RuntimeError('Reviewed audio reference must cover the locked one-minute window')
    raw = subprocess.run(['ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(source)],
                         check=True, capture_output=True, timeout=45)
    actual = json.loads(raw.stdout)
    keys = {'video': ('width', 'height', 'avg_frame_rate', 'start_time', 'nb_frames'),
            'audio': ('sample_rate', 'channels', 'start_time')}
    for kind, fields in keys.items():
        expected = next(stream for stream in locked['probe']['streams'] if stream['codec_type'] == kind)
        stream = next((row for row in actual['streams'] if row['codec_type'] == kind), {})
        if any(str(stream.get(key)) != str(expected[key]) for key in fields):
            raise RuntimeError(f'Locked broadcast {kind} stream metadata differs')
    if float(actual['format']['duration']) < 2580 or contact.get('source_fps') != 30:
        raise RuntimeError('Locked broadcast timing does not cover the scoring timeline')
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-ss', '2520', '-i', str(source),
                    '-t', '60', '-map', '0:a:0', '-f', 'null', '-'],
                   check=True, capture_output=True, timeout=45)


def check_environment(root, *, require_docker=False):
    root = Path(root).resolve()
    for name in ("ffmpeg", "ffprobe"):
        executable = shutil.which(name)
        if not executable:
            raise RuntimeError("Organizer executable unavailable: " + name)
        subprocess.run([executable, "-version"], check=True, capture_output=True, timeout=15)
    manifest = root / "environment/support/materials.lock.json"
    if not manifest.is_file():
        raise RuntimeError("Organizer materials lock unavailable")
    materials = json.loads(manifest.read_text(encoding="utf-8-sig"))
    locked = {item['package_path']: item for item in materials['files']}
    paths = list(locked)
    required = root / "tests/required_host_assets.json"
    paths += json.loads(required.read_text(encoding="utf-8"))["files"]
    for name in paths:
        path = root / name
        if Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("Invalid organizer asset path: " + name)
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError("Organizer asset unavailable: " + name)
        if name in locked and (path.stat().st_size != locked[name]['bytes'] or sha(path) != locked[name]['sha256']):
            raise RuntimeError('Organizer asset does not match frozen bytes/SHA-256: ' + name)
        if path.suffix == ".json":
            json.loads(path.read_text(encoding="utf-8-sig"))
    name = 'environment/materials/match.mp4'
    check_broadcast(root / name, locked[name], root / 'tests')
    if require_docker:
        docker = shutil.which("docker")
        if not docker:
            raise RuntimeError("Organizer Docker replay runner unavailable")
        for args in (["info", "--format", "{{.ServerVersion}}"],
                     ["image", "inspect", "omniale:v1.0", "--format", "{{.Id}}"]):
            subprocess.run([docker, *args], check=True, capture_output=True, timeout=20)

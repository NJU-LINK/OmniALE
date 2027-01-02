"""Recover only registered, unmarked development frames from the original scenes."""
from hashlib import sha256
from pathlib import Path
import subprocess


def recover_frame(scene, target, entry, video_entry):
    spec = entry['recover_from_frame']
    if (not scene.is_file() or scene.is_symlink()
            or sha256(scene.read_bytes()).hexdigest() != video_entry['sha256']):
        raise ValueError(f'Cannot recover {entry["path"]}: missing or changed scene.mp4')
    try:
        command = ['ffmpeg', '-nostdin', '-v', 'error']
        png = subprocess.run(command + ['-ss', str(spec['seconds']), '-i', str(scene),
                  '-frames:v', '1', '-c:v', 'png', '-threads', '1', '-f', 'image2pipe', '-'],
                  timeout=30, capture_output=True, check=True).stdout
        if sha256(png).hexdigest() != entry['sha256']:
            # Encoder builds may compress the same lossless pixels differently.
            pixels = subprocess.run(command + ['-i', 'pipe:0', '-frames:v', '1', '-pix_fmt',
                       'rgb24', '-f', 'rawvideo', '-'], input=png, capture_output=True,
                       timeout=30, check=True).stdout
            if sha256(pixels).hexdigest() != spec['rgb24_sha256']:
                raise ValueError(f'Recovered pixels differ for {entry["path"]}')
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f'FFmpeg could not restore {entry["path"]}') from exc
    target.parent.mkdir(parents=True, exist_ok=True)
    with Path(target).open('xb') as stream:
        stream.write(png)

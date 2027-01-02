"""Publish native mixdown evidence only after Blender finishes writing the WAV."""
import os
from pathlib import Path
import tempfile
import time
import wave

import bpy


def _complete_pcm(path):
    try:
        with wave.open(str(path), 'rb') as audio:
            sample_bytes = audio.getnchannels() * audio.getsampwidth()
            # The mixdown job starts the data chunk with an unfinalized size.
            frames = audio.getnframes()
            if audio.getsampwidth() != 2 or frames == 0 or frames * sample_bytes >= path.stat().st_size:
                return False
            audio.setpos(frames - 1)
            return len(audio.readframes(1)) == sample_bytes
    except (FileNotFoundError, EOFError, wave.Error):
        return False


def mixdown_wav(path, **options):
    path = Path(path).resolve()
    with tempfile.TemporaryDirectory(prefix='.mixdown-', dir=path.parent) as temp:
        pending = Path(temp) / path.name
        status = bpy.ops.sound.mixdown('EXEC_DEFAULT', filepath=str(pending), relative_path=False,
                                      container='WAV', codec='PCM', format='S16', accuracy=1024,
                                      split_channels=False, **options)
        if 'FINISHED' not in status:
            raise RuntimeError(f'Blender mixdown did not start: {status}')
        deadline = time.monotonic() + 120
        while not _complete_pcm(pending):
            if time.monotonic() >= deadline:
                raise RuntimeError('Blender mixdown did not produce a complete PCM WAV')
            time.sleep(0.05)
        os.replace(pending, path)

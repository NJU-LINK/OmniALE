"""Decode a time interval from the first audio stream of a local media file."""
import json
import math
from pathlib import Path
import subprocess

import numpy as np


def decode(path, start=0.0, end=None, channel=None, rate=None):
    """Return mono float32 samples and sample rate. Times are in seconds."""
    if not math.isfinite(start) or start < 0 or (end is not None and not start < end < math.inf):
        raise ValueError("Expected 0 <= start < end in seconds")
    source = str(Path(path).resolve(strict=True))
    info = subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
        "stream=sample_rate,channels", "-of", "json", source,
    ])
    streams = json.loads(info)["streams"]
    if not streams:
        raise ValueError(f"No audio stream in {path}")
    stream = streams[0]
    if rate is None:
        rate = int(stream["sample_rate"])
    if rate <= 0:
        raise ValueError("Sample rate must be positive")

    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", str(start), "-i", source, "-map", "0:a:0"]
    if end is not None:
        cmd.extend(["-t", str(end - start)])
    if channel is not None:
        if not 0 <= channel < stream["channels"]:
            raise ValueError(f"Expected a channel index from 0 to {stream['channels'] - 1}")
        cmd.extend(["-af", f"pan=mono|c0=c{channel}"])
    pcm = subprocess.check_output([*cmd, "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"])
    samples = np.frombuffer(pcm, dtype="<f4")
    if not samples.size or not np.isfinite(samples).all():
        raise ValueError(f"Empty or non-finite audio in the selected interval of {path}")
    return samples, rate

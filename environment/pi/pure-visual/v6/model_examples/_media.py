"""Small I/O helpers shared by the examples in this directory."""
import json
from pathlib import Path
import subprocess

import numpy as np


def audio(path, rate, seconds=None):
    """Decode the first audio stream to mono float32 at the requested rate."""
    duration = [] if seconds is None else ["-t", str(seconds)]
    pcm = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", "0:a:0",
        *duration, "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"
    ])
    samples = np.frombuffer(pcm, dtype="<f4").copy()
    if not samples.size:
        raise ValueError(f"Empty audio stream in {path}")
    return samples


def image(path):
    import cv2

    frame = cv2.imread(str(path))
    if frame is None:
        raise ValueError(f"Cannot decode image {path}")
    return frame


def session(path):
    import onnxruntime as ort

    return ort.InferenceSession(str(path), providers=ort.get_available_providers())


def save_json(path, rows):
    Path(path).write_text(json.dumps(rows, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
                          encoding="utf-8")
    print(f"{path}: {len(rows)} records")

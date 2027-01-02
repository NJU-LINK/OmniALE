#!/usr/bin/env python3
"""Shared audio, DSP, math, and model-loading utilities for code2av_vocal_mv/v1 evaluator."""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
from scipy.signal import correlate

EVAL_DIR = Path(__file__).resolve().parent
REF_DIR = EVAL_DIR.parent / "gt"


def clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, float(v)))


def ramp(v: float, lo: float, hi: float) -> float:
    if hi <= lo:
        return 1.0 if v >= hi else 0.0
    return clamp((float(v) - lo) / (hi - lo))


def band_score(v: float, low_zero: float, low_full: float, high_full: float, high_zero: float) -> float:
    """Trapezoidal band score in [0, 1]."""
    v = float(v)
    if v <= low_zero or v >= high_zero:
        return 0.0
    if low_full <= v <= high_full:
        return 1.0
    if v < low_full:
        return ramp(v, low_zero, low_full)
    return 1.0 - ramp(v, high_full, high_zero)


def ffprobe_info(media_path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_streams", "-show_format", "-of", "json",
        str(media_path),
    ]
    return json.loads(subprocess.check_output(cmd, text=True))


def parse_frac(rate_str: str) -> float:
    if "/" in str(rate_str):
        num, den = str(rate_str).split("/", 1)
        return float(num) / max(float(den), 1e-9)
    return float(rate_str)


def decode_audio(media_path: Path, sr: int = 48000, channels: int = 2) -> np.ndarray:
    """Decode any audio/video container to float32 array shape (N,) if mono or (N, C) if multi-channel."""
    raw = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(media_path),
        "-vn", "-ac", str(channels), "-ar", str(sr), "-f", "f32le", "-",
    ])
    arr = np.frombuffer(raw, dtype=np.float32)
    if channels == 1:
        return arr.copy()
    n = len(arr) // channels
    return arr[: n * channels].reshape(n, channels).copy()


def rms_db(x: np.ndarray) -> float:
    if len(x) == 0:
        return -120.0
    val = float(np.sqrt(np.mean(np.square(x, dtype=np.float64)) + 1e-12))
    return 20.0 * math.log10(val + 1e-12)


def max_norm_xcorr(a: np.ndarray, b: np.ndarray, max_lag_samples: int | None = None) -> tuple[float, int]:
    """Normalized Pearson cross-correlation peak between 1D signals a and b."""
    n = min(len(a), len(b))
    if n < 64:
        return 0.0, 0
    x = a[:n].astype(np.float64)
    y = b[:n].astype(np.float64)
    x -= x.mean()
    y -= y.mean()
    nx = float(np.linalg.norm(x))
    ny = float(np.linalg.norm(y))
    if nx < 1e-9 or ny < 1e-9:
        return 0.0, 0
    c = correlate(x, y, mode="full", method="fft") / (nx * ny)
    mid = n - 1
    if max_lag_samples is not None:
        lo = max(0, mid - max_lag_samples)
        hi = min(len(c), mid + max_lag_samples + 1)
        win = c[lo:hi]
        idx = int(np.argmax(np.abs(win)))
        return float(win[idx]), int(lo + idx - mid)
    idx = int(np.argmax(np.abs(c)))
    return float(c[idx]), int(idx - mid)


def load_gt() -> dict[str, Any]:
    return json.loads((REF_DIR / "gt_music.json").read_text(encoding="utf-8"))


def load_anchors() -> dict[str, Any]:
    p = REF_DIR / "anchors.json"
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))

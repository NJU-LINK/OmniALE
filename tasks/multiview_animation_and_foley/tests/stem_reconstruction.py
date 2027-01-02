"""Independent measurement of lossless Phoenix stems on a common sample grid."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from delivery_checks import inside, strict_json
from gate_errors import run_tool


def integer_bit_depth(stream):
    """Read integer PCM/FLAC bit depth, ignoring missing, zero or N/A raw fields."""
    for key in ("bits_per_raw_sample", "bits_per_sample"):
        value = stream.get(key)
        if isinstance(value, bool) or value is None:
            continue
        try:
            bits = int(value)
        except (TypeError, ValueError):
            continue
        if 1 <= bits <= 64:
            return bits
    raise ValueError("Unknown integer bit depth")


def reconstruction_metrics(mix, total, count, integer_depths):
    """Keep the rounding allowance, then test both isolated and sustained errors."""
    depth = min(integer_depths, default=None)
    rounding = max(1e-5, (count + 1) * 2.0 ** -depth) if depth is not None else 1e-5
    delta = total - mix
    peak = float(np.max(np.abs(delta)))
    rms = float(np.sqrt(np.mean(delta ** 2)))
    mix_rms = float(np.sqrt(np.mean(mix ** 2)))
    if not np.isfinite([peak, rms, mix_rms]).all() or mix_rms == 0:
        raise ValueError("Expected finite samples and a non-silent mix")
    peak_limit = 0.002
    rms_limit = min(0.0002, 0.01 * mix_rms)
    return {
        "stem_count": count, "lowest_integer_bits": depth, "rounding_limit": rounding,
        "peak_error": peak, "rms_error": rms, "mix_rms": mix_rms,
        "peak_limit": peak_limit, "rms_limit": rms_limit,
        "passed": peak <= rounding or (peak <= peak_limit and rms <= rms_limit),
    }


def measure_stems(root):
    """The inspector must first confirm a common start. Never auto-align or rescale."""
    layout = strict_json(inside(root, "delivery.json"))
    stems = layout["stems"]
    if not isinstance(stems, list) or not stems:
        raise ValueError("A nonempty stem list is required")
    paths = [inside(root, name) for name in [layout["mix"], *stems]]
    if len(set(paths)) != len(paths) or any(not p.is_file() or p.is_symlink() for p in paths):
        raise ValueError("Expected distinct regular files for the mix and every stem")

    depths = []
    with TemporaryDirectory() as tmp:
        raw = Path(tmp) / "audio.f64"
        for i, path in enumerate(paths):
            probe = run_tool(["ffprobe", "-v", "error", "-select_streams", "a",
                              "-show_streams", "-of", "json", path])
            stream, = json.loads(probe.stdout)["streams"]
            codec = stream["codec_name"]
            if path.suffix.lower() not in (".wav", ".flac") or not (
                codec.startswith(("pcm_f", "pcm_s", "pcm_u")) or codec == "flac"
            ):
                raise ValueError("Expected lossless PCM WAV or FLAC")
            if not codec.startswith("pcm_f"):
                depths.append(integer_bit_depth(stream))
            fmt = (int(stream["sample_rate"]), int(stream["channels"]), stream.get("channel_layout"))
            run_tool(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-y", "-i", path,
                      "-map", "0:a:0", "-f", "f64le", raw])
            samples = np.fromfile(raw, dtype="<f8")
            if not samples.size or not np.isfinite(samples).all():
                raise ValueError("Expected nonempty finite audio")
            if i == 0:
                mix, grid = samples, fmt
                total = np.zeros_like(mix)
            else:
                if samples.shape != mix.shape or fmt[:2] != grid[:2] or (
                    fmt[2] and grid[2] and fmt[2] != grid[2]
                ):
                    raise ValueError("Different sample grids require independent alignment review")
                total += samples
    result = reconstruction_metrics(mix, total, len(stems), depths)
    result.update(sample_rate=grid[0], channels=grid[1], frames=mix.size // grid[1],
                  mix=layout["mix"], stems=stems)
    return result

"""Deterministic Foley measurements for the submitted film."""

import argparse
import hashlib
import json
import subprocess
from functools import lru_cache
from itertools import combinations
from pathlib import Path

import numpy as np

try:
    from .delivery_layout import normalize_stem_paths
except ImportError:
    from delivery_layout import normalize_stem_paths

RATE = 48000
HOP = 240
FPS = 30
FRAME_COUNT = 210
SUBMISSION = Path("/submission")
SOURCE = Path(__file__).resolve().parents[1]
PRIMARY = ("T1.mp4", "scene.blend", "delivery.json")
REQUIRED = ("T1.mp4", "scene.blend", "delivery.json", "README.md")


def resolve_submission(root):
    """Prefer the submission root when it holds primary deliverables; avoid stray root README shadowing submission/."""
    root = Path(root).resolve()
    if any((root / name).exists() or (root / name).is_symlink() for name in PRIMARY):
        return root
    legacy = root / "submission"
    if not legacy.is_symlink() and legacy.is_dir() and any(
        (legacy / name).exists() or (legacy / name).is_symlink() for name in PRIMARY
    ):
        return legacy.resolve()
    if any((root / name).exists() or (root / name).is_symlink() for name in REQUIRED):
        return root
    if not legacy.is_symlink() and legacy.is_dir() and any(
        (legacy / name).exists() or (legacy / name).is_symlink() for name in REQUIRED
    ):
        return legacy.resolve()
    return root


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def submitted_file(root, name):
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError(f"Missing or invalid submission path {name!r}")
    return path


def decode(path, movie=False):
    filters = ["-af", "aresample=48000:async=1:first_pts=0"] if movie else []
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            str(path),
            "-map",
            "0:a:0",
            *filters,
            "-ac",
            "2",
            "-ar",
            str(RATE),
            "-f",
            "f32le",
            "-",
        ]
    )
    x = np.frombuffer(raw, dtype="<f4").reshape(-1, 2).astype(float)
    if not np.isfinite(x).all() or abs(len(x) - 7 * RATE) > (1024 if movie else 0):
        raise ValueError(f"Invalid 7-second audio {path.name}")
    return x[: 7 * RATE]


def onset_times(audio):
    from scipy.signal import find_peaks

    window = 960
    padded = np.pad(audio, ((window // 2, window // 2), (0, 0)))
    frames = np.lib.stride_tricks.sliding_window_view(padded, window, axis=0)[::HOP]
    spectral = np.abs(np.fft.rfft(frames * np.hanning(window), axis=-1))
    compressed = np.log1p(10 * spectral[:, :, 1:])
    flux = np.maximum(np.diff(compressed, axis=0, prepend=0), 0).mean(axis=(1, 2))
    envelope = np.sqrt(np.mean(frames**2, axis=(1, 2)))
    audible_level = max(10 ** (-42 / 20), envelope.max() * 10 ** (-20 / 20))
    floor = np.median(flux)
    noise = np.median(abs(flux - floor))
    scale = max(0.006, np.quantile(flux, 0.99))
    peaks, _ = find_peaks(
        flux,
        height=max(floor + 4 * noise, 0.22 * scale),
        prominence=0.15 * scale,
        distance=round(0.09 * RATE / HOP),
    )
    starts = []
    for peak in peaks:
        if envelope[peak : peak + 8].max() < audible_level:
            continue
        index = peak
        while index > max(1, peak - 6) and flux[index - 1] > 0.2 * flux[peak]:
            index -= 1
        starts.append(index * HOP / RATE)
    return starts


def projected_x(position, camera):
    matrix = np.asarray(camera["world_to_cam"])
    x, _, z, _ = matrix @ [*position, 1.0]
    if z >= -0.001:
        return None
    k = camera["K"]
    value = (k[0][0] * x / -z + k[0][2]) / (2 * k[0][2])
    return float(value) if 0 <= value <= 1 else None


def visual_events(track, camera, anchors):
    if [row["frame"] for row in track] != list(range(FRAME_COUNT)):
        raise ValueError("Expected the submitted Blender trajectory at frames 0–209")
    events = []
    required = {
        item["id"]: item["frame"]
        for item in anchors["sync_anchors_S1_S10"]
        if "frame" in item and item["id"] != "S10"
    }
    definitions = [
        (f"S{i}", required[f"S{i}"], key, 0.003, False, True)
        for i, key in enumerate(
            ["right_foot", "left_foot", "right_foot", "left_foot", "right_foot"], 1
        )
    ]
    definitions.extend(
        [
            ("S6", required["S6"], "gap", 0.01, False, True),
            ("S7", required["S7"], "gap", 0.02, True, True),
            ("S8", required["S8"], "bottom", 0.006, False, True),
            ("S9", required["S9"], "bottom", 0.006, False, True),
            ("closing_left_step", 116, "left_foot", 0.003, False, False),
            ("closing_right_step", 122, "right_foot", 0.003, False, False),
            ("settle", 190, "bottom", 0.006, False, False),
        ]
    )
    for name, anchor, key, limit, rising, scored in definitions:

        def value(i, key=key):
            value = track[i].get(key)
            if value is None:
                return None
            return value[2] if key.endswith("_foot") else value

        candidates = []
        for i in range(anchor - 7, anchor + 8):
            before, now, after = (value(j) for j in (i - 1, i, i + 1))
            if before is None or now is None or after is None:
                continue
            crosses = (
                before <= limit < min(now, after) if rising else before > limit >= max(now, after)
            )
            if key == "bottom":
                crosses = before > limit >= now
            if crosses:
                candidates.append(i)
        frame = min(candidates, key=lambda f: (abs(f - anchor), f), default=None)
        # The crate position approximates the hand at grasp and release.
        x = (
            projected_x(track[frame][key if key.endswith("_foot") else "box"], camera)
            if frame is not None
            else None
        )
        events.append(
            {
                "id": name,
                "frame": frame,
                "time": frame / FPS if frame is not None else None,
                "x": x,
                "scored": scored,
            }
        )
    return events


def match(events, onsets):
    ordered = sorted(
        ((i, e["time"]) for i, e in enumerate(events) if e["time"] is not None),
        key=lambda item: item[1],
    )

    @lru_cache(None)
    def best(i, j):
        if i == len(ordered) or j == len(onsets):
            return 0, 0, 0.0, ()
        event, time = ordered[i]
        options = [best(i + 1, j), best(i, j + 1)]
        dt = round(onsets[j] - time, 8)
        if -0.04 <= dt <= 0.06:
            main, extra, cost, pairs = best(i + 1, j + 1)
            scored = int(events[event]["scored"])
            options.append(
                (main + scored, extra + 1 - scored, cost - abs(dt), ((event, j),) + pairs)
            )
        return max(options, key=lambda x: x[:3])

    return dict(best(0, 0)[3])


def db(power):
    return 10 * np.log10(np.maximum(power, 1e-12))


def rms_peak(audio, seconds, duration):
    start = max(0, round(seconds * RATE))
    stop = min(len(audio), round((seconds + duration) * RATE))
    block = audio[start:stop]
    window = round(0.025 * RATE)
    if len(block) < window:
        return -120.0
    power = np.r_[0.0, np.cumsum(np.mean(block**2, axis=1))]
    return float(db(((power[window:] - power[:-window]) / window).max()))


def pan(audio, seconds):
    start = max(0, round(seconds * RATE))
    stop = min(len(audio), start + round(0.08 * RATE))
    left, right = db(np.mean(audio[start:stop] ** 2, axis=0))
    return float(right - left)


SYNC_FRAMES = (20, 42, 62, 84, 106, 126, 152, 162, 178)


def synchronization(onsets):
    # Compare integer sample positions so both tolerance boundaries are inclusive.
    samples = sorted(round(t * RATE) for t in onsets)
    matches = []
    for frame in SYNC_FRAMES:
        center = frame * RATE // FPS
        offsets = [n - center for n in samples if -1920 <= n - center <= 2880]
        delta = min(offsets, key=abs, default=None)
        matches.append(
            {
                "frame": frame,
                "hit": int(delta is not None),
                "error_ms": None if delta is None else delta * 1000 / RATE,
            }
        )
    return round(8 * sum(row["hit"] for row in matches) / len(matches), 4), matches


def mono_level(signal, start, duration):
    block = signal[round(start * RATE) : round((start + duration) * RATE)]
    return float(10 * np.log10(np.mean(block**2) + 1e-12))


def spectrum(signal, times):
    values = []
    for time in times:
        block = signal[round((time - 0.08) * RATE) : round((time + 0.08) * RATE)]
        power = abs(np.fft.rfft(block * np.hanning(len(block)))) ** 2
        freq = np.fft.rfftfreq(len(block), 1 / RATE)
        values.append(np.array([power[freq >= 2500].sum(), power @ freq]) / (power.sum() + 1e-12))
    return np.mean(values, axis=0)


def dynamics(movie, times):
    # The spectral and hierarchy measures use the mono fold-down of PCM16.
    mono = np.clip(np.rint(movie * 32768), -32768, 32767).mean(axis=1) / 32768
    levels = [
        rms_peak(movie, times[k] - 0.08, 0.20) if times[k] is not None else None
        for k in ("S8", "S9")
    ]
    first, second = levels
    end = times["settle"]
    tail = rms_peak(movie, end + 0.18, 7 - end - 0.18) if end is not None else None
    peak = max(mono_level(mono, i / RATE, 0.025) for i in range(0, len(mono) - 1200, HOP))
    slam = max(mono_level(mono, 5.35 + i * 0.01, 0.025) for i in range(15))
    steps = (0.567, 1.300, 2.000)
    baseline = np.mean([mono_level(mono, time - 0.04, 0.12) for time in steps])
    hf, centroid = abs(spectrum(mono, steps) - spectrum(mono, (2.800, 3.833, 4.067)))
    scores = {
        "impact_difference": int(None not in levels and first - second >= 3.5),
        "impact_hierarchy": int(first is not None and peak - slam <= 3 and first - baseline >= 2),
        "decay": int(first is not None and tail is not None and first - tail >= 18),
        "material": int(centroid >= 300 or hf >= 0.05),
    }
    return scores, {
        "impact_dbfs": levels,
        "tail_dbfs": tail,
        "peak_dbfs": peak,
        "slam_dbfs": slam,
        "step_dbfs": baseline,
        "centroid_delta_hz": centroid,
        "high_band_delta": hf,
    }


def spatial(movie, events, onsets):
    links = match(events, onsets)
    points = [
        (events[i]["x"], pan(movie, onsets[j]))
        for i, j in links.items()
        if events[i]["x"] is not None
    ]
    comparisons = [
        sorted(pair) for pair in combinations(points, 2) if abs(pair[0][0] - pair[1][0]) >= 0.08
    ]
    hits = sum(right[1] - left[1] >= 1 for left, right in comparisons)
    ratio = hits / max(1, len(comparisons))
    span = float(np.ptp([p for _, p in points])) if points else 0.0
    score = 2 if ratio >= 0.90 and span >= 6 else int(ratio >= 0.75)
    return score, {"compared": len(comparisons), "consistent": hits, "span_db": span}


def assess(movie, stems, events):
    stem_times = sorted(t for stem in stems for t in onset_times(stem))
    pool = [t for t in onset_times(movie) if any(abs(t - s) <= 0.035 for s in stem_times)]
    sync, matches = synchronization(pool)
    scores, levels = dynamics(movie, {e["id"]: e["time"] for e in events})
    stereo, evidence = spatial(movie, events, pool)
    scores.update(synchronization=sync, spatial=stereo)
    return {
        "scores": scores,
        "total": round(sum(scores.values()), 4),
        "matches": matches,
        "levels": levels,
        "stereo": evidence,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--submission", type=Path, default=SUBMISSION)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    submission = resolve_submission(args.submission)
    path = submitted_file(submission, "T1.mp4")
    movie = decode(path, movie=True)
    empty_times = dict.fromkeys(("S8", "S9", "settle"))
    material = dynamics(movie, empty_times)[0]["material"]
    write_json(args.output / "material.json", material)
    index = submission / "delivery.json"
    layout = load_json(index) if index.is_file() and not index.is_symlink() else {}
    names = normalize_stem_paths(layout)
    stems = []
    for name in names:
        try:
            source = submitted_file(submission, name)
            stems.append(decode(source))
        except (ValueError, TypeError, OSError, subprocess.SubprocessError):
            continue
    if not (args.evidence / "track.json").is_file():
        events = [{"id": k, "time": None, "x": None, "scored": False} for k in empty_times]
    else:
        events = load_events(args.evidence)
    result = assess(movie, stems, events)
    result["movie_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    write_json(args.output / "audio-metrics.json", result)


def load_events(evidence):
    track = load_json(evidence / "track.json")
    camera = load_json(SOURCE / "cameras.json")["cameras"]["T1"]
    anchors = load_json(SOURCE / "ground_truth/gt_anchors.json")
    return visual_events(track, camera, anchors)


if __name__ == "__main__":
    main()

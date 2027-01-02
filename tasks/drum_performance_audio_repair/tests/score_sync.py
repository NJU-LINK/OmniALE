"""Pure-code audio-visual sync evaluator using only frozen visual timestamps.

No reference audio is ever loaded during scoring. Each repair region is scored as:
    score_r = G_r * (12.0 * matched_r / total_r)

where:
  - G_r in {0, 1} is a zero-lag Pearson cross-correlation gate between the
    submitted audio's 1D onset-flux envelope and a Gaussian-smoothed pulse train
    built from the frozen discrete visual annotations (|best_lag| <= 45 ms and
    peak Pearson r >= 0.15). The gate checks timing coherence over the region.
  - matched_r / total_r is one-to-one onset matching within ±tol_ms using the
    same high-resolution (48 kHz, hop=128) adaptive onset detector.

Run example:
  uv run --no-project --python 3.13 --with numpy python score_sync.py ^
      --audio repaired.wav ^
      --truth event_annotations.json ^
      --checklist event_checklist_50.json ^
      --run-controls
"""

import argparse
import json
import subprocess
import wave
from pathlib import Path
import numpy as np

SAMPLE_RATE = 48000
N_FFT = 1024
HOP_LENGTH = 128          # ~2.67 ms at 48 kHz
PULSE_SIGMA_SEC = 0.025   # Gaussian smoothing width for visual timestamps
MAX_LAG_MS = 250
LAG_STEP_MS = 5
LAG_GATE_MS = 45          # |best_lag| must be within ±45 ms
MIN_PEAK_CORR = 0.15      # minimum Pearson correlation at best lag (metronome ~0.09, clean >=0.21)
DEFAULT_TOL_MS = 80       # per-hit onset match tolerance (±80 ms = 2 frames at 25 fps)
PADDING_SEC = 0.35
POINTS_PER_REGION = 12


def load_mono_audio(path: Path, ffmpeg: Path | None = None, timeout: float | None = None) -> tuple[int, np.ndarray]:
    """Load WAV natively (16/24/32-bit PCM) or decode any media via ffmpeg."""
    if path.suffix.lower() == ".wav" and ffmpeg is None:
        with wave.open(str(path), "rb") as wf:
            sr = wf.getframerate()
            nch = wf.getnchannels()
            sw = wf.getsampwidth()
            raw = wf.readframes(wf.getnframes())
        if sw == 2:
            data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        elif sw == 4:
            data = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
        elif sw == 3:
            b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3)
            x = b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16)
            x = np.where(x >= 0x800000, x - 0x1000000, x)
            data = x.astype(np.float32) / 8388608.0
        else:
            raise ValueError(f"Unsupported WAV sample width: {sw} bytes")
        return sr, data.reshape(-1, nch).mean(axis=1)

    exe = str(ffmpeg) if ffmpeg is not None else "ffmpeg"
    pcm = subprocess.check_output([
        exe, "-hide_banner", "-v", "error", "-i", str(path),
        "-map", "0:a:0", "-ac", "1", "-ar", str(SAMPLE_RATE),
        "-f", "f32le", "-acodec", "pcm_f32le", "pipe:1",
    ], timeout=timeout)
    return SAMPLE_RATE, np.frombuffer(pcm, dtype="<f4").copy()


def onset_flux_1d(mono: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray]:
    """Compute 1D log-compressed positive spectral flux."""
    pad = N_FFT // 2
    y = np.pad(mono, (pad, pad))
    n_frames = 1 + (len(y) - N_FFT) // HOP_LENGTH
    idx = np.arange(N_FFT)[None, :] + (np.arange(n_frames) * HOP_LENGTH)[:, None]
    spec = np.abs(np.fft.rfft(y[idx] * np.hanning(N_FFT)[None, :], axis=1))
    log_spec = np.log1p(10.0 * spec)
    diff = np.maximum(0.0, np.diff(log_spec, axis=0, prepend=log_spec[:1]))
    flux = diff.mean(axis=1)
    times = np.arange(n_frames, dtype=np.float64) * HOP_LENGTH / sr
    return times, flux


def pearson_lag_gate(
    times: np.ndarray,
    flux: np.ndarray,
    refs: np.ndarray,
    start_sec: float,
    end_sec: float,
) -> dict:
    """Check whether zero-lag is the global Pearson correlation peak in [-250, +250] ms."""
    mask = (times >= start_sec) & (times <= end_sec)
    t_win = times[mask]
    f_win = flux[mask]
    if len(f_win) < 10 or float(np.std(f_win)) < 1e-5:
        return {"gate": 0, "best_lag_ms": None, "best_corr": 0.0, "zero_corr": 0.0}

    f_z = (f_win - np.mean(f_win)) / np.std(f_win)
    lags_ms = np.arange(-MAX_LAG_MS, MAX_LAG_MS + 1, LAG_STEP_MS)
    corrs = np.zeros(len(lags_ms), dtype=np.float64)

    for i, lag_ms in enumerate(lags_ms):
        pulse = np.zeros_like(t_win)
        shift = lag_ms / 1000.0
        for r in refs:
            d = t_win - (r + shift)
            m = np.abs(d) <= 4.0 * PULSE_SIGMA_SEC
            pulse[m] += np.exp(-0.5 * (d[m] / PULSE_SIGMA_SEC) ** 2)
        s = float(np.std(pulse))
        if s > 1e-8:
            corrs[i] = float(np.mean(f_z * ((pulse - np.mean(pulse)) / s)))

    best_idx = int(np.argmax(corrs))
    zero_idx = int(np.argmin(np.abs(lags_ms)))
    best_lag_ms = int(lags_ms[best_idx])
    best_corr = float(corrs[best_idx])
    zero_corr = float(corrs[zero_idx])
    gate = int(abs(best_lag_ms) <= LAG_GATE_MS and best_corr >= MIN_PEAK_CORR)
    return {
        "gate": gate,
        "best_lag_ms": best_lag_ms,
        "best_corr": round(best_corr, 4),
        "zero_corr": round(zero_corr, 4),
    }


def detect_onsets(
    times: np.ndarray,
    flux: np.ndarray,
    win_sec: float = 0.40,
    delta_std: float = 0.55,
    min_sep_sec: float = 0.055,
) -> np.ndarray:
    """Local adaptive peak picking with attack backtracking."""
    if len(flux) < 5 or float(np.max(flux)) < 1e-4:
        return np.array([], dtype=np.float64)
    dt = float(times[1] - times[0])
    hw = max(3, int(round(win_sec / (2.0 * dt))))
    n = len(flux)
    cs = np.concatenate([[0.0], np.cumsum(flux)])
    cs2 = np.concatenate([[0.0], np.cumsum(flux * flux)])
    i0 = np.maximum(0, np.arange(n) - hw)
    i1 = np.minimum(n, np.arange(n) + hw + 1)
    mean = (cs[i1] - cs[i0]) / (i1 - i0)
    std = np.sqrt(np.maximum(0.0, (cs2[i1] - cs2[i0]) / (i1 - i0) - mean ** 2))
    thresh = np.maximum(mean + delta_std * std, 0.08 * np.percentile(flux, 95))

    is_peak = np.zeros(n, dtype=bool)
    is_peak[1:-1] = (flux[1:-1] >= flux[:-2]) & (flux[1:-1] > flux[2:]) & (flux[1:-1] > thresh[1:-1])
    cand = np.where(is_peak)[0]

    order = cand[np.argsort(-flux[cand])]
    min_sep = int(round(min_sep_sec / dt))
    kept: list[int] = []
    for c in order:
        if all(abs(int(c) - k) >= min_sep for k in kept):
            kept.append(int(c))
    kept.sort()

    back_limit = int(round(0.035 / dt))
    onsets = []
    for k in kept:
        j = k
        floor_v = 0.25 * flux[k]
        while j > max(0, k - back_limit) and flux[j - 1] < flux[j] and flux[j] > floor_v:
            j -= 1
        onsets.append(float(times[j]))
    return np.asarray(onsets, dtype=np.float64)


def match_1to1(refs: np.ndarray, dets: np.ndarray, tol_sec: float) -> list[tuple[int, int, float]]:
    """Optimal one-to-one matching for equal-width intervals on sorted 1D timestamps."""
    r_order = np.argsort(refs)
    d_order = np.argsort(dets)
    r_s, d_s = refs[r_order], dets[d_order]
    i = j = 0
    matches = []
    while i < len(r_s) and j < len(d_s):
        diff = float(d_s[j] - r_s[i])
        if abs(diff) <= tol_sec + 1e-9:
            matches.append((int(r_order[i]), int(d_order[j]), diff))
            i += 1
            j += 1
        elif d_s[j] < r_s[i] - tol_sec:
            j += 1
        else:
            i += 1
    return matches


def evaluate_audio(
    mono: np.ndarray,
    sr: int,
    truth_regions: dict,
    checklist_regions: dict | None = None,
    tol_ms: float = DEFAULT_TOL_MS,
) -> dict:
    """Evaluate all 5 regions and return total score out of 60."""
    tol_sec = tol_ms / 1000.0
    per_region = {}
    total_score = 0.0
    total_raw_matched = 0
    total_items = 0
    gates_passed = 0

    for region in ("E1", "E2", "E3", "E4", "E5"):
        spec = truth_regions[region]
        start_sec, end_sec = spec["support_sec"]
        for span in spec.get("continuous_spans", []):
            end_sec = min(end_sec, span["test_start_sec"])

        s0 = max(0, int(round((start_sec - PADDING_SEC) * sr)))
        s1 = min(len(mono), int(round((end_sec + PADDING_SEC) * sr)))
        times, flux = onset_flux_1d(mono[s0:s1], sr)
        times = times + s0 / sr

        dense_events = [event for event in spec["events"] if start_sec <= event["test_sec"] < end_sec]
        dense_refs = np.asarray([event["test_sec"] for event in dense_events], dtype=np.float64)
        gate_info = pearson_lag_gate(times, flux, dense_refs, start_sec, end_sec)

        # Per-hit matching uses checklist (10 items/region) if provided, else dense events.
        if checklist_regions is not None:
            items = [it for it in checklist_regions[region]["items"] if not it.get("is_span")]
        else:
            items = dense_events
        hit_refs = np.asarray([it["test_sec"] for it in items], dtype=np.float64)
        dets = detect_onsets(times, flux)
        matches = match_1to1(hit_refs, dets, tol_sec)
        matched_onsets = {i: {"onset_sec": round(float(dets[j]), 6),
                              "signed_error_ms": round(error * 1000.0, 2)}
                          for i, j, error in matches}

        matched = len(matches)
        total = len(items)
        raw_score = POINTS_PER_REGION * matched / total if total else 0.0
        gated_score = gate_info["gate"] * raw_score

        total_score += gated_score
        total_raw_matched += matched
        total_items += total
        gates_passed += gate_info["gate"]

        per_region[region] = {
            **gate_info,
            "matched": matched,
            "total": total,
            "raw_score": round(raw_score, 2),
            "score": round(gated_score, 2),
            "events": {
                item["id"]: {
                    "score": int(bool(gate_info["gate"]) and i in matched_onsets),
                    "reference_sec": item["test_sec"],
                    "observation": matched_onsets.get(i),
                }
                for i, item in enumerate(items)
            },
            "mean_abs_err_ms": round(float(np.mean([abs(m[2]) * 1000.0 for m in matches])), 1) if matches else None,
        }

    return {
        "score_60": round(total_score, 2),
        "gates_passed": gates_passed,
        "raw_matched": total_raw_matched,
        "total_items": total_items,
        "tolerance_ms": tol_ms,
        "regions": per_region,
    }


def shift_signal(x: np.ndarray, sr: int, shift_ms: float) -> np.ndarray:
    s = int(round(shift_ms * sr / 1000.0))
    out = np.zeros_like(x)
    if s == 0:
        return x.copy()
    if s > 0:
        out[s:] = x[:-s]
    else:
        out[:s] = x[-s:]
    return out


def build_controls(mono: np.ndarray, sr: int) -> dict[str, np.ndarray]:
    muted_e4 = mono.copy()
    muted_e4[int(70.36 * sr):int(71.20 * sr)] = 0.0

    rng = np.random.default_rng(42)
    noise = rng.normal(0.0, 0.1, len(mono)).astype(np.float32)

    metro = np.zeros_like(mono)
    click_len = int(0.015 * sr)
    click = np.exp(-np.arange(click_len) / (0.003 * sr)) * np.sin(2.0 * np.pi * 1000.0 * np.arange(click_len) / sr)
    for t in np.arange(0.0, len(mono) / sr - 0.02, 0.20):
        i = int(round(t * sr))
        metro[i:i + click_len] += 0.5 * click

    return {
        "original_0ms": mono,
        "shift_+80ms": shift_signal(mono, sr, 80),
        "shift_+120ms": shift_signal(mono, sr, 120),
        "shift_+200ms": shift_signal(mono, sr, 200),
        "shift_-200ms": shift_signal(mono, sr, -200),
        "e4_muted_0.84s": muted_e4,
        "silence": np.zeros_like(mono),
        "white_noise": noise,
        "metronome_200ms": metro,
    }


def print_summary(label: str, res: dict) -> None:
    parts = []
    for rk, rv in res["regions"].items():
        lag = "NA" if rv["best_lag_ms"] is None else f"{rv['best_lag_ms']:+d}"
        parts.append(f"{rk}:{rv['score']:4.1f}({rv['matched']}/{rv['total']},lag={lag})")
    print(f"{label:<18} | score={res['score_60']:5.1f}/60 | gates={res['gates_passed']}/5 | raw={res['raw_matched']:2d}/{res['total_items']} | {' '.join(parts)}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", type=Path, required=True, help="Candidate WAV or MP4 path")
    parser.add_argument("--truth", type=Path, required=True, help="Frozen dense event_annotations.json")
    parser.add_argument("--checklist", type=Path, default=None, help="Optional 50-item event_checklist_50.json")
    parser.add_argument("--ffmpeg", type=Path, default=None, help="Optional ffmpeg path for non-WAV input")
    parser.add_argument("--tol-ms", type=float, default=DEFAULT_TOL_MS, help="Per-hit match tolerance in ms (default: 80)")
    parser.add_argument("--run-controls", action="store_true", help="Also run shift/mute/noise/metronome controls")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args()

    sr, mono = load_mono_audio(args.audio, args.ffmpeg)
    truth_regions = json.loads(args.truth.read_text(encoding="utf-8-sig"))["regions"]
    checklist_regions = (
        json.loads(args.checklist.read_text(encoding="utf-8-sig"))["regions"]
        if args.checklist is not None else None
    )

    if args.run_controls:
        report = {}
        for label, sig in build_controls(mono, sr).items():
            res = evaluate_audio(sig, sr, truth_regions, checklist_regions, args.tol_ms)
            report[label] = res
            print_summary(label, res)
    else:
        report = evaluate_audio(mono, sr, truth_regions, checklist_regions, args.tol_ms)
        print_summary(args.audio.name, report)

    if args.out is not None:
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Axis 3 (10 pts): ITU-R BS.1770-5 Mixing Compliance, Vocal-to-Accompaniment Ratio, Unmasking & Stereo Field.

Paper groundings:
- ITU-R BS.1770-5 / EBU R128: Integrated LUFS, 4x oversampled True Peak, and short-term LRA (pyloudnorm).
- AutoMix / Diff-MST (ISMIR 2023-2025): Active-phrase Vocal-to-Accompaniment Ratio (VAR),
  1-4 kHz band-limited vocal intelligibility SNR & pocket unmasking, and stereo Mid/Side phase coherence.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pyloudnorm as pyln
from scipy.signal import butter, filtfilt, resample_poly

from eval_utils import REF_DIR, band_score, decode_audio, load_gt, max_norm_xcorr, ramp


def eval_loudness_and_dynamics(mix_48k_st: np.ndarray) -> dict[str, Any]:
    """A3.1 (3.00 pts): Integrated LUFS, 4x oversampled True Peak (dBTP), and LRA."""
    sr = 48000
    meter = pyln.Meter(sr)
    lufs = float(meter.integrated_loudness(mix_48k_st.astype(np.float64)))

    # 4x oversampled True Peak
    up = resample_poly(mix_48k_st.astype(np.float64), 4, 1, axis=0)
    tp_lin = float(np.max(np.abs(up)))
    true_peak_dbtp = 20.0 * math.log10(max(tp_lin, 1e-9))

    # Approximate EBU R128 LRA via 3.0s sliding blocks (1.0s hop)
    blk = 3 * sr
    hop = sr
    st_lufs = []
    for i in range(0, max(1, len(mix_48k_st) - blk + 1), hop):
        seg = mix_48k_st[i : i + blk].astype(np.float64)
        val = float(meter.integrated_loudness(seg))
        if math.isfinite(val) and val > -70.0:
            st_lufs.append(val)
    if st_lufs:
        arr = np.asarray(st_lufs, dtype=np.float64)
        rel_gate = lufs - 20.0 if math.isfinite(lufs) else -70.0
        gated = arr[arr >= rel_gate]
        lra = float(np.percentile(gated, 95) - np.percentile(gated, 10)) if len(gated) >= 4 else 0.0
    else:
        lra = 0.0

    s_lufs = 1.2 * band_score(lufs, -24.0, -16.0, -10.5, -7.0)
    s_tp = 1.0 * (1.0 - ramp(true_peak_dbtp, -0.8, 0.25))
    s_lra = 0.8 * band_score(lra, 0.8, 2.8, 14.0, 22.0)

    return {
        "score": round(s_lufs + s_tp + s_lra, 4),
        "max_score": 3.0,
        "integrated_lufs": round(lufs, 2),
        "true_peak_dbtp": round(true_peak_dbtp, 2),
        "lra_lu": round(lra, 2),
        "subscores": {"lufs": round(s_lufs, 4), "true_peak": round(s_tp, 4), "lra": round(s_lra, 4)},
    }


def eval_vocal_accomp_ratio(
    mix_48k_mono: np.ndarray,
    acc_48k_mono: np.ndarray,
    ref_vox_48k_mono: np.ndarray,
    gt: dict[str, Any],
) -> tuple[dict[str, Any], np.ndarray, np.ndarray, np.ndarray]:
    """A3.2 (3.50 pts): Active-phrase Vocal-to-Accompaniment Ratio (VAR) inside mix."""
    n = min(len(mix_48k_mono), len(acc_48k_mono), len(ref_vox_48k_mono))
    m = mix_48k_mono[:n].astype(np.float64)
    a = acc_48k_mono[:n].astype(np.float64)
    v = ref_vox_48k_mono[:n].astype(np.float64)

    _, lag = max_norm_xcorr(m, v, max_lag_samples=int(0.045 * 48000))
    if lag > 0:
        v_al = np.pad(v, (lag, 0))[:n]
    elif lag < 0:
        v_al = np.pad(v, (0, -lag))[-lag : -lag + n]
    else:
        v_al = v

    active_20hz = np.asarray(gt["vocal_active_mask_20hz"], dtype=bool)
    hop = 2400  # 50 ms at 48 kHz
    n_f = min(len(active_20hz), n // hop)
    mask_samples = np.repeat(active_20hz[:n_f], hop)
    L = len(mask_samples)

    X = np.column_stack([v_al[:L][mask_samples], a[:L][mask_samples]])
    y = m[:L][mask_samples]
    coef, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
    g_v = float(np.clip(coef[0], 0.0, 5.0))
    g_a = float(np.clip(coef[1], 0.0, 5.0))

    v_full = g_v * v_al[:L]
    a_full = (m[:L] - v_full) if g_a < 0.30 else (g_a * a[:L])

    rms_v = float(np.sqrt(np.mean(v_full[mask_samples] ** 2) + 1e-12))
    rms_a = float(np.sqrt(np.mean(a_full[mask_samples] ** 2) + 1e-12))
    var_db = 20.0 * math.log10(max(rms_v, 1e-7) / max(rms_a, 1e-7))

    score = round(3.5 * band_score(var_db, -7.0, -0.5, 6.5, 14.5), 4)
    res = {
        "score": score,
        "max_score": 3.5,
        "var_db": round(var_db, 2),
        "estimated_g_vocal": round(g_v, 4),
        "estimated_g_accomp": round(g_a, 4),
        "vocal_lag_ms": round(lag / 48.0, 2),
    }
    return res, v_full, a_full, mask_samples


def eval_unmasking_and_stereo(
    mix_48k_st: np.ndarray,
    acc_48k_st: np.ndarray,
    v_in_mix: np.ndarray,
    a_in_mix: np.ndarray,
    mask_samples: np.ndarray,
) -> dict[str, Any]:
    """A3.3 (3.50 pts): Deterministic 1-4 kHz vocal intelligibility SNR, pocket headroom & stereo field."""
    sr = 48000
    b, a = butter(4, [1000.0 / (0.5 * sr), 4000.0 / (0.5 * sr)], btype="band")

    # 1. Band-limited 1-4 kHz Vocal Intelligibility SNR on vocal-active frames (1.25 pts)
    v_14 = filtfilt(b, a, v_in_mix)
    a_14 = filtfilt(b, a, a_in_mix)
    e_v_14 = float(np.sqrt(np.mean(v_14[mask_samples] ** 2) + 1e-12))
    e_a_14 = float(np.sqrt(np.mean(a_14[mask_samples] ** 2) + 1e-12))
    snr_1_4k_db = 20.0 * math.log10(max(e_v_14, 1e-7) / max(e_a_14, 1e-7))
    s_intel = 1.25 * ramp(snr_1_4k_db, -3.0, 4.0)

    # 2. 1-4 kHz vocal-pocket unmasking: mix vs raw accompaniment energy rise during singing (0.75 pts)
    mix_mono = np.mean(mix_48k_st, axis=1)
    acc_mono = np.mean(acc_48k_st, axis=1)
    L = len(mask_samples)
    mix_14 = filtfilt(b, a, mix_mono[:L].astype(np.float64))
    acc_14 = filtfilt(b, a, acc_mono[:L].astype(np.float64))
    e_mix_14 = float(np.sqrt(np.mean(mix_14[mask_samples] ** 2) + 1e-12))
    e_raw_acc_14 = float(np.sqrt(np.mean(acc_14[mask_samples] ** 2) + 1e-12))
    pocket_headroom_db = 20.0 * math.log10(max(e_mix_14, 1e-7) / max(e_raw_acc_14, 1e-7))
    s_pocket = 0.75 * ramp(pocket_headroom_db, 0.5, 3.0)

    # 3. Stereo field: Side/Mid ratio & L-R phase correlation (1.50 pts)
    L_ch, R_ch = mix_48k_st[:, 0].astype(np.float64), mix_48k_st[:, 1].astype(np.float64)
    La, Ra = acc_48k_st[:, 0].astype(np.float64), acc_48k_st[:, 1].astype(np.float64)
    mid_a = 0.5 * (La + Ra)
    side_a = 0.5 * (La - Ra)
    sm_ratio = float(np.sqrt(np.mean(side_a ** 2) + 1e-12) / (np.sqrt(np.mean(mid_a ** 2) + 1e-12)))
    r_lr = float(np.corrcoef(L_ch, R_ch)[0, 1]) if np.std(L_ch) > 1e-7 and np.std(R_ch) > 1e-7 else 1.0
    s_width = 0.75 * ramp(sm_ratio, 0.015, 0.12)
    s_phase = 0.75 * band_score(r_lr, -0.25, 0.25, 0.96, 0.999)

    total = round(s_intel + s_pocket + s_width + s_phase, 4)
    return {
        "score": total,
        "max_score": 3.5,
        "vocal_1_4k_snr_db": round(snr_1_4k_db, 2),
        "vocal_pocket_1_4k_headroom_db": round(pocket_headroom_db, 2),
        "accomp_side_mid_ratio": round(sm_ratio, 4),
        "mix_lr_phase_corr": round(r_lr, 4),
        "subscores": {
            "band_1_4k_intelligibility": round(s_intel, 4),
            "vocal_pocket_unmasking": round(s_pocket, 4),
            "stereo_width": round(s_width, 4),
            "phase_coherence": round(s_phase, 4),
        },
    }


def evaluate_mixing(submission_dir: Path) -> dict[str, Any]:
    gt = load_gt()
    mix_48k_st = decode_audio(submission_dir / "mix.wav", sr=48000, channels=2)
    acc_48k_st = decode_audio(submission_dir / "accompaniment.wav", sr=48000, channels=2)
    ref_vox_48k = decode_audio(REF_DIR / "ref_vocals.wav", sr=48000, channels=1)

    a31 = eval_loudness_and_dynamics(mix_48k_st)
    a32, v_in_mix, a_in_mix, mask_samples = eval_vocal_accomp_ratio(
        np.mean(mix_48k_st, axis=1),
        np.mean(acc_48k_st, axis=1),
        ref_vox_48k,
        gt,
    )
    a33 = eval_unmasking_and_stereo(mix_48k_st, acc_48k_st, v_in_mix, a_in_mix, mask_samples)

    total = round(a31["score"] + a32["score"] + a33["score"], 4)
    return {
        "axis3_score": total,
        "max_score": 10.0,
        "a31_loudness": a31,
        "a32_var": a32,
        "a33_unmasking_stereo": a33,
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("submission_dir", type=Path)
    args = p.parse_args()
    print(json.dumps(evaluate_mixing(args.submission_dir), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

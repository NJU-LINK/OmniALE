#!/usr/bin/env python3
"""Axis 1 (25 pts): Vocal-Accompaniment Harmonic Compatibility, Tonnetz Trajectory & Rhythmic Alignment.

Paper groundings:
- Krumhansl & Schmuckler (1990): Tonal key-profile stability.
- Plomp & Levelt (1965) / ISMIR Harmony Evaluation: Sensory consonance weighting of vocal F0 vs accompaniment chroma.
- Harte, Sandler & Gasser (ISMIR 2006): 6D Tonal Centroid (Tonnetz) harmonic progression trajectory + circular null Z-score.
- Raffel et al. (ISMIR 2014): mir_eval.beat F-measure.
- Li et al. (CVPR 2021, AIST++/FACT): BeatAlign Gaussian kernel + circular-shift rhythmic causality Z-score.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import librosa
import mir_eval
import numpy as np

from eval_utils import REF_DIR, clamp, decode_audio, load_gt, max_norm_xcorr, ramp

# Krumhansl-Kessler (1990) probe-tone profiles (0=C .. 11=B)
KK_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88], dtype=np.float64)
KK_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17], dtype=np.float64)

# Plomp-Levelt / music-theoretic consonance weights by semitone interval d = (c - vocal_pc) % 12
CONSONANCE_WEIGHTS = np.array([
    1.00,  # 0: unison / octave
    0.05,  # 1: minor 2nd (sharp dissonance)
    0.55,  # 2: major 2nd
    0.88,  # 3: minor 3rd
    0.90,  # 4: major 3rd
    0.78,  # 5: perfect 4th
    0.20,  # 6: tritone
    0.95,  # 7: perfect 5th
    0.82,  # 8: minor 6th
    0.85,  # 9: major 6th
    0.55,  # 10: minor 7th
    0.15,  # 11: major 7th (clash unless resolved)
], dtype=np.float64)


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na < 1e-9 or nb < 1e-9:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def eval_key_and_scale(chroma_20hz: np.ndarray, active_mask: np.ndarray, gt: dict[str, Any]) -> dict[str, Any]:
    """A1.1 (5.00 pts): Krumhansl key stability, reference chroma similarity, and diatonic purity."""
    active_frac = float(np.mean(active_mask)) if len(active_mask) else 0.0
    if active_frac < 0.10 or int(np.sum(active_mask)) < 20:
        return {"score": 0.0, "max_score": 5.0, "active_frac": round(active_frac, 4)}

    pc = np.mean(chroma_20hz[:, active_mask], axis=1).astype(np.float64)
    pc_norm = pc / (np.sum(pc) + 1e-9)

    tonic = int(gt["true_tonic_pc"])
    mode = str(gt["true_mode"]).lower()
    target_tpl = np.roll(KK_MAJOR if mode == "major" else KK_MINOR, tonic)
    rel_tonic = (tonic + 9) % 12 if mode == "major" else (tonic + 3) % 12
    rel_tpl = np.roll(KK_MINOR if mode == "major" else KK_MAJOR, rel_tonic)

    ks_main = float(np.corrcoef(pc_norm, target_tpl)[0, 1]) if np.std(pc_norm) > 1e-8 else 0.0
    ks_rel = float(np.corrcoef(pc_norm, rel_tpl)[0, 1]) if np.std(pc_norm) > 1e-8 else 0.0
    if not np.isfinite(ks_main):
        ks_main = 0.0
    if not np.isfinite(ks_rel):
        ks_rel = 0.0
    ks_eff = max(ks_main, 0.85 * ks_rel)

    gt_pc = np.asarray(gt["krumhansl_profile_12"], dtype=np.float64)
    gt_cos = _cosine(pc_norm, gt_pc)

    allowed = [int(x) for x in gt["allowed_pitch_classes"]]
    in_scale = float(np.sum(pc_norm[allowed]))

    raw = 0.40 * ramp(ks_eff, 0.25, 0.72) + 0.30 * ramp(gt_cos, 0.74, 0.94) + 0.30 * ramp(in_scale, 0.68, 0.88)
    gate = ramp(active_frac, 0.25, 0.65)
    score = round(5.0 * gate * raw, 4)
    return {
        "score": score,
        "max_score": 5.0,
        "active_frac": round(active_frac, 4),
        "krumhansl_corr": round(ks_main, 4),
        "krumhansl_eff": round(ks_eff, 4),
        "ref_chroma_cos": round(gt_cos, 4),
        "in_scale_ratio": round(in_scale, 4),
        "pitch_class_dist": [round(float(x), 4) for x in pc_norm],
    }


def eval_vertical_consonance(
    chroma_20hz: np.ndarray,
    rms_db_20hz: np.ndarray,
    gt: dict[str, Any],
) -> dict[str, Any]:
    """A1.2a (5.00 pts): Plomp-Levelt frame-level consonance between voiced vocal F0 and accompaniment."""
    voiced = np.asarray(gt["vocal_voiced"], dtype=bool)
    f0_hz = np.asarray(gt["vocal_f0_hz"], dtype=np.float64)
    n = min(len(voiced), chroma_20hz.shape[1], len(rms_db_20hz))
    if n < 20 or int(np.sum(voiced[:n])) < 10:
        return {"score": 0.0, "max_score": 5.0, "mean_consonance": 0.0, "active_vocal_coverage": 0.0}

    voiced_idx = np.where(voiced[:n] & (f0_hz[:n] > 40.0))[0]
    active_voiced_idx = [int(i) for i in voiced_idx if rms_db_20hz[i] > -42.0]
    cov = len(active_voiced_idx) / max(len(voiced_idx), 1)
    if len(active_voiced_idx) < 10:
        return {"score": 0.0, "max_score": 5.0, "mean_consonance": 0.0, "active_vocal_coverage": round(cov, 4)}

    cons_vals = []
    for i in active_voiced_idx:
        v_midi = float(librosa.hz_to_midi(f0_hz[i]))
        v_pc = int(round(v_midi)) % 12
        c_vec = chroma_20hz[:, i].astype(np.float64) ** 2
        s = float(np.sum(c_vec))
        if s <= 1e-9:
            continue
        p_c = c_vec / s
        # Rotate weights so index 0 aligns with v_pc
        w_rot = np.roll(CONSONANCE_WEIGHTS, v_pc)
        cons_vals.append(float(np.dot(p_c, w_rot)))

    mean_cons = float(np.mean(cons_vals)) if cons_vals else 0.0
    # Harmonic-filtered pow2 chroma: wrong-key ~0.640, coherent in-key >= 0.705
    score = round(5.0 * ramp(cov, 0.40, 0.80) * ramp(mean_cons, 0.650, 0.705), 4)
    return {
        "score": score,
        "max_score": 5.0,
        "mean_consonance": round(mean_cons, 4),
        "active_vocal_coverage": round(cov, 4),
        "n_evaluated_frames": len(cons_vals),
    }


def eval_tonnetz_trajectory(y_24k: np.ndarray, gt: dict[str, Any]) -> dict[str, Any]:
    """A1.2b (5.00 pts): Beat-synchronous 6D Tonnetz progression (Harte 2006) + 200-shift null Z-score."""
    ref_beats = np.asarray(gt["ref_beats_s"], dtype=np.float64)
    ref_tonnetz = np.asarray(gt["ref_beat_tonnetz"], dtype=np.float64)
    if len(ref_beats) < 16 or len(ref_tonnetz) < 12:
        return {"score": 0.0, "max_score": 5.0, "tonnetz_cos": 0.0, "null_z": 0.0}

    hop = 512
    sr = 24000
    chroma = librosa.feature.chroma_cqt(y=y_24k, sr=sr, hop_length=hop)
    tonnetz = librosa.feature.tonnetz(chroma=chroma)  # (6, T)
    times = librosa.frames_to_time(np.arange(tonnetz.shape[1]), sr=sr, hop_length=hop)

    n_intervals = min(len(ref_beats) - 1, len(ref_tonnetz))
    sub_vecs = np.zeros((n_intervals, 6), dtype=np.float64)
    for i in range(n_intervals):
        mask = (times >= ref_beats[i]) & (times < ref_beats[i + 1])
        if np.any(mask):
            v = np.mean(tonnetz[:, mask], axis=1)
        else:
            idx = int(np.argmin(np.abs(times - ref_beats[i])))
            v = tonnetz[:, idx]
        nv = float(np.linalg.norm(v))
        sub_vecs[i] = v / nv if nv > 1e-9 else 0.0

    ref_vecs = ref_tonnetz[:n_intervals].copy()
    norms = np.linalg.norm(ref_vecs, axis=1, keepdims=True)
    ref_vecs = np.divide(ref_vecs, np.maximum(norms, 1e-9))

    real_sims = np.sum(sub_vecs * ref_vecs, axis=1)
    sim_real = float(np.mean(real_sims))

    # 200 deterministic circular shifts >= 4 beats away (at least 1 bar)
    min_shift = 4
    valid_shifts = [k for k in range(min_shift, n_intervals - min_shift)]
    rng = np.random.default_rng(20261127)
    if len(valid_shifts) > 200:
        chosen_shifts = rng.choice(valid_shifts, size=200, replace=False)
    else:
        chosen_shifts = np.asarray(valid_shifts, dtype=int)

    null_sims = []
    for k in chosen_shifts:
        shifted = np.roll(sub_vecs, int(k), axis=0)
        null_sims.append(float(np.mean(np.sum(shifted * ref_vecs, axis=1))))
    null_mean = float(np.mean(null_sims)) if null_sims else 0.0
    null_std = float(np.std(null_sims)) if null_sims else 1.0
    z_score = (sim_real - null_mean) / max(null_std, 1e-4)

    s_abs = 2.5 * ramp(sim_real, 0.25, 0.72)
    s_z = 2.5 * ramp(z_score, 0.4, 3.0)
    return {
        "score": round(s_abs + s_z, 4),
        "max_score": 5.0,
        "tonnetz_cos": round(sim_real, 4),
        "null_mean": round(null_mean, 4),
        "null_std": round(null_std, 4),
        "null_z": round(z_score, 4),
    }


def _bidir_beat_align(events_a: np.ndarray, events_b: np.ndarray, sigma: float = 0.08) -> float:
    if len(events_a) < 4 or len(events_b) < 4:
        return 0.0
    d_ab = np.min(np.abs(events_a[:, None] - events_b[None, :]), axis=1)
    d_ba = np.min(np.abs(events_b[:, None] - events_a[None, :]), axis=1)
    p = float(np.mean(np.exp(-(d_ab ** 2) / (2.0 * sigma ** 2))))
    r = float(np.mean(np.exp(-(d_ba ** 2) / (2.0 * sigma ** 2))))
    return (2.0 * p * r) / max(p + r, 1e-9)


def eval_rhythm_and_beats(y_24k: np.ndarray, ref_acc_24k: np.ndarray, gt: dict[str, Any]) -> dict[str, Any]:
    """A1.3a (6.00 pts) + A1.3b (4.00 pts): Beat F1, bidirectional BeatAlign & circular onset causality."""
    ref_beats = np.asarray(gt["ref_beats_s"], dtype=np.float64)
    sr = 24000
    hop_beat = 512

    oenv_beat = librosa.onset.onset_strength(y=y_24k, sr=sr, hop_length=hop_beat)
    tempo_est, beat_frames = librosa.beat.beat_track(onset_envelope=oenv_beat, sr=sr, hop_length=hop_beat)
    est_beats = librosa.frames_to_time(beat_frames, sr=sr, hop_length=hop_beat)

    f1_1x = float(mir_eval.beat.f_measure(ref_beats, est_beats, f_measure_threshold=0.07)) if len(est_beats) >= 4 else 0.0
    # Metrical half/double-time allowance (0.95 factor per standard MIR beat-tracking tolerance)
    f1_half = float(mir_eval.beat.f_measure(ref_beats, est_beats[::2], f_measure_threshold=0.07)) if len(est_beats) >= 8 else 0.0
    est_dbl = np.sort(np.concatenate([est_beats, 0.5 * (est_beats[:-1] + est_beats[1:])])) if len(est_beats) >= 4 else est_beats
    f1_dbl = float(mir_eval.beat.f_measure(ref_beats, est_dbl, f_measure_threshold=0.07)) if len(est_dbl) >= 8 else 0.0
    f1_ref_even = float(mir_eval.beat.f_measure(ref_beats[::2], est_beats, f_measure_threshold=0.07)) if len(est_beats) >= 4 else 0.0
    f1_ref_odd = float(mir_eval.beat.f_measure(ref_beats[1::2], est_beats, f_measure_threshold=0.07)) if len(est_beats) >= 4 else 0.0
    beat_f1 = max(f1_1x, 0.95 * f1_half, 0.95 * f1_dbl, 0.95 * f1_ref_even, 0.95 * f1_ref_odd)

    # Strong accompaniment onset peaks for BeatAlign
    hop_on = 256
    oenv_on = librosa.onset.onset_strength(y=y_24k, sr=sr, hop_length=hop_on)
    on_frames = librosa.onset.onset_detect(onset_envelope=oenv_on, sr=sr, hop_length=hop_on, backtrack=False, delta=0.10, wait=5)
    est_onsets = librosa.frames_to_time(on_frames, sr=sr, hop_length=hop_on)
    bidir_ba = _bidir_beat_align(est_onsets, ref_beats, sigma=0.08)

    score_a13a = round(3.0 * ramp(beat_f1, 0.25, 0.72) + 3.0 * ramp(bidir_ba, 0.42, 0.70), 4)

    # A1.3b: 50 Hz triangularly smoothed (60ms) onset envelope causality vs reference accompaniment
    hop_50 = 480  # exact 20 ms at 24 kHz
    tri = np.array([0.25, 0.50, 0.25], dtype=np.float64)
    o_sub = np.convolve(librosa.onset.onset_strength(y=y_24k, sr=sr, hop_length=hop_50).astype(np.float64), tri, mode="same")
    o_ref = np.convolve(librosa.onset.onset_strength(y=ref_acc_24k, sr=sr, hop_length=hop_50).astype(np.float64), tri, mode="same")
    m = min(len(o_sub), len(o_ref))
    o_sub = o_sub[:m] - np.mean(o_sub[:m])
    o_ref = o_ref[:m] - np.mean(o_ref[:m])
    denom = float(np.linalg.norm(o_sub) * np.linalg.norm(o_ref))
    if denom < 1e-9 or m < 300:
        r_real, z_rhythm = 0.0, 0.0
    else:
        r_real, best_lag = max_norm_xcorr(o_sub, o_ref, max_lag_samples=2)
        min_shift = 150  # 3.0s at 50 Hz
        rng = np.random.default_rng(20261128)
        shifts = rng.integers(min_shift, max(min_shift + 1, m - min_shift), size=200)
        null_r = [float(np.dot(np.roll(o_sub, int(k)), o_ref) / denom) for k in shifts]
        z_rhythm = (r_real - float(np.mean(null_r))) / max(float(np.std(null_r)), 1e-4)

    score_a13b = round(2.0 * ramp(r_real, 0.05, 0.28) + 2.0 * ramp(z_rhythm, 1.0, 3.5), 4)
    tempo_val = float(np.atleast_1d(tempo_est)[0])
    return {
        "a13a_score": score_a13a,
        "a13b_score": score_a13b,
        "score": round(score_a13a + score_a13b, 4),
        "max_score": 10.0,
        "est_tempo_bpm": round(tempo_val, 2),
        "ref_tempo_bpm": round(float(gt["median_bpm"]), 2),
        "beat_f1_1x": round(f1_1x, 4),
        "beat_f1_effective": round(beat_f1, 4),
        "bidir_beat_align": round(bidir_ba, 4),
        "onset_xcorr_real": round(r_real, 4),
        "onset_null_z": round(z_rhythm, 4),
    }


def evaluate_harmony_and_rhythm(submission_dir: Path) -> dict[str, Any]:
    gt = load_gt()
    sr = 24000
    y_acc = decode_audio(submission_dir / "accompaniment.wav", sr=sr, channels=1)
    y_ref_acc = decode_audio(REF_DIR / "ref_accompaniment.wav", sr=sr, channels=1)

    hop_20hz = 1200  # 50 ms exact at 24 kHz
    chroma_20hz = librosa.feature.chroma_cqt(y=y_acc, sr=sr, hop_length=hop_20hz)
    y_harm = librosa.effects.harmonic(y_acc, margin=2.0)
    chroma_harm_20hz = librosa.feature.chroma_cqt(y=y_harm, sr=sr, hop_length=hop_20hz)
    rms_20hz = librosa.feature.rms(y=y_acc, frame_length=2048, hop_length=hop_20hz)[0]
    rms_db_20hz = 20.0 * np.log10(rms_20hz + 1e-12)
    active_mask = rms_db_20hz > -45.0

    a11 = eval_key_and_scale(chroma_20hz, active_mask, gt)
    a12a = eval_vertical_consonance(chroma_harm_20hz, rms_db_20hz, gt)
    a12b = eval_tonnetz_trajectory(y_acc, gt)
    a13 = eval_rhythm_and_beats(y_acc, y_ref_acc, gt)

    total = round(a11["score"] + a12a["score"] + a12b["score"] + a13["score"], 4)
    return {
        "axis1_score": total,
        "max_score": 25.0,
        "a11_key_scale": a11,
        "a12a_consonance": a12a,
        "a12b_tonnetz": a12b,
        "a13_rhythm_beats": a13,
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("submission_dir", type=Path)
    args = p.parse_args()
    print(json.dumps(evaluate_harmony_and_rhythm(args.submission_dir), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

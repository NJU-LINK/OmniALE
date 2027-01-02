#!/usr/bin/env python3
"""Axis 2 (25 pts): Accompaniment Prompt Adherence (APA), Audiobox Aesthetics, & Macro-Structure Richness.

Paper groundings:
- Grachten & Nistal (Sony CSL, ICASSP 2025, arXiv:2503.06346): Accompaniment Prompt Adherence (APA) via LAION larger_clap_music.
- Nistal et al. (ISMIR 2024, Diff-A-Riff): Distributional FAD / MMD^2 diagnostic with Ledoit-Wolf shrinkage covariance.
- Tjandra et al. (Meta FAIR, Feb 2025, arXiv:2502.05139): Meta Audiobox Aesthetics (CE, CU, PC, PQ) anchor-normalized.
- Yang & Lerch (2020, MGEval) & Foote (2000): Macro energy arc, non-mechanical-loop novelty, pitch-class entropy & groove richness.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

import librosa
import numpy as np
import torch
import torch.nn.functional as F
from scipy.linalg import sqrtm
from sklearn.covariance import LedoitWolf
from transformers import ClapModel, ClapProcessor

from eval_utils import REF_DIR, decode_audio, load_anchors, load_gt, ramp

CLAP_MODEL_ID = "laion/larger_clap_music"
_CLAP_CACHE: tuple[ClapModel, ClapProcessor, torch.device] | None = None
_AES_PRED = None


def get_clap() -> tuple[ClapModel, ClapProcessor, torch.device]:
    global _CLAP_CACHE
    if _CLAP_CACHE is None:
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        try:
            model = ClapModel.from_pretrained(CLAP_MODEL_ID, local_files_only=True)
            proc = ClapProcessor.from_pretrained(CLAP_MODEL_ID, local_files_only=True)
        except Exception:
            model = ClapModel.from_pretrained(CLAP_MODEL_ID)
            proc = ClapProcessor.from_pretrained(CLAP_MODEL_ID)
        model = model.to(device).eval()
        _CLAP_CACHE = (model, proc, device)
    return _CLAP_CACHE


def get_audiobox():
    global _AES_PRED
    if _AES_PRED is None:
        from audiobox_aesthetics.infer import initialize_predictor
        _AES_PRED = initialize_predictor()
    return _AES_PRED


def extract_clap_windows(y_48k_mono: np.ndarray, window_s: float = 8.0, hop_s: float = 2.0) -> np.ndarray:
    """Extract L2-normalized 512-D LAION CLAP music embeddings across sliding 8s windows."""
    model, proc, device = get_clap()
    sr = 48000
    w_len = int(round(window_s * sr))
    h_len = int(round(hop_s * sr))
    chunks = []
    for start in range(0, max(1, len(y_48k_mono) - w_len + 1), h_len):
        seg = y_48k_mono[start : start + w_len]
        if len(seg) < w_len:
            seg = np.pad(seg, (0, w_len - len(seg)))
        chunks.append(seg.astype(np.float32))
    if not chunks:
        chunks.append(np.pad(y_48k_mono, (0, max(0, w_len - len(y_48k_mono)))).astype(np.float32)[:w_len])

    embs = []
    with torch.inference_mode():
        for i in range(0, len(chunks), 8):
            batch_audio = chunks[i : i + 8]
            inputs = proc(audio=batch_audio, sampling_rate=sr, return_tensors="pt", padding=True)
            feats = model.get_audio_features(
                input_features=inputs["input_features"].to(device),
                is_longer=inputs.get("is_longer").to(device) if "is_longer" in inputs else None,
            )
            feats = F.normalize(feats, p=2, dim=-1).cpu().numpy()
            embs.append(feats)
    return np.vstack(embs).astype(np.float64)


def frechet_distance_shrunk(X: np.ndarray, Y: np.ndarray) -> float:
    """Numerically stable Fréchet Distance using Ledoit-Wolf shrinkage covariance."""
    mu1 = np.mean(X, axis=0)
    mu2 = np.mean(Y, axis=0)
    sig1 = LedoitWolf(assume_centered=False).fit(X).covariance_
    sig2 = LedoitWolf(assume_centered=False).fit(Y).covariance_
    diff = mu1 - mu2
    covmean = sqrtm(sig1 @ sig2)
    if np.iscomplexobj(covmean):
        covmean = covmean.real
    fd = float(np.dot(diff, diff) + np.trace(sig1) + np.trace(sig2) - 2.0 * np.trace(covmean))
    return max(0.0, fd)


def mmd2_rbf(X: np.ndarray, Y: np.ndarray) -> float:
    """Unbiased RBF MMD^2 diagnostic (Diff-A-Riff / KAD style)."""
    xx = X @ X.T
    yy = Y @ Y.T
    xy = X @ Y.T
    # On unit-norm vectors: ||a - b||^2 = 2 - 2 a.b ; sigma=1.0 -> exp(-(1 - dot))
    k_xx = np.exp(-(1.0 - xx))
    k_yy = np.exp(-(1.0 - yy))
    k_xy = np.exp(-(1.0 - xy))
    np.fill_diagonal(k_xx, 0.0)
    np.fill_diagonal(k_yy, 0.0)
    nx, ny = len(X), len(Y)
    t1 = float(np.sum(k_xx)) / max(nx * (nx - 1), 1)
    t2 = float(np.sum(k_yy)) / max(ny * (ny - 1), 1)
    t3 = 2.0 * float(np.mean(k_xy))
    return max(0.0, t1 + t2 - t3)


def eval_apa(mix_48k_mono: np.ndarray, anchors: dict[str, Any]) -> dict[str, Any]:
    """A2.1 (8.00 pts): Accompaniment Prompt Adherence (Grachten & Nistal ICASSP 2025)."""
    C = extract_clap_windows(mix_48k_mono)
    if "R_embeddings" in anchors and "R_prime_embeddings" in anchors:
        R = np.asarray(anchors["R_embeddings"], dtype=np.float64)
        Rp = np.asarray(anchors["R_prime_embeddings"], dtype=np.float64)
    else:
        ref_mix = decode_audio(REF_DIR / "ref_mix.wav", sr=48000, channels=1)
        R = extract_clap_windows(ref_mix)
        # Fallback synthetic mismatch if anchors not yet frozen
        Rp = extract_clap_windows(ref_mix[::-1])

    fad_CR = frechet_distance_shrunk(C, R)
    fad_CRp = frechet_distance_shrunk(C, Rp)
    fad_RRp = float(anchors.get("fad_R_Rprime") or frechet_distance_shrunk(R, Rp))
    apa = 0.5 + (fad_CRp - fad_CR) / max(2.0 * fad_RRp, 1e-6)
    mmd2 = mmd2_rbf(C, R)

    n_pair = min(len(C), len(R))
    mean_pair_cos = float(np.mean(np.sum(C[:n_pair] * R[:n_pair], axis=1)))

    apa_lo = float(anchors.get("apa_lower_bound", 0.30))
    apa_hi = float(anchors.get("apa_upper_bound", 0.90))
    cos_lo = float(anchors.get("cos_lower_bound", 0.55))
    cos_hi = float(anchors.get("cos_upper_bound", 0.92))

    score = round(6.0 * ramp(apa, apa_lo, apa_hi) + 2.0 * ramp(mean_pair_cos, cos_lo, cos_hi), 4)
    return {
        "score": score,
        "max_score": 8.0,
        "apa": round(apa, 5),
        "fad_C_R": round(fad_CR, 5),
        "fad_C_Rprime": round(fad_CRp, 5),
        "fad_R_Rprime": round(fad_RRp, 5),
        "mmd2_C_R": round(mmd2, 5),
        "paired_clap_cos": round(mean_pair_cos, 5),
    }


def compute_audiobox_raw(mix_48k_mono: np.ndarray, accomp_48k_mono: np.ndarray) -> dict[str, Any]:
    pred = get_audiobox()
    res = pred.forward([
        {"path": torch.from_numpy(mix_48k_mono[None, :].astype(np.float32)), "sample_rate": 48000},
        {"path": torch.from_numpy(accomp_48k_mono[None, :].astype(np.float32)), "sample_rate": 48000},
    ])
    m, a = res[0], res[1]
    composite = 0.40 * float(m["CE"]) + 0.35 * float(m["PQ"]) + 0.15 * float(a["PC"]) + 0.10 * float(a["CE"])
    return {
        "mix": {k: round(float(v), 4) for k, v in m.items()},
        "accomp": {k: round(float(v), 4) for k, v in a.items()},
        "composite": round(composite, 4),
    }


def eval_audiobox(mix_48k_mono: np.ndarray, accomp_48k_mono: np.ndarray, anchors: dict[str, Any]) -> dict[str, Any]:
    """A2.2 (9.00 pts): Meta Audiobox Aesthetics anchor-normalized."""
    raw = compute_audiobox_raw(mix_48k_mono, accomp_48k_mono)
    lo = float(anchors.get("audiobox_lower_anchor", 2.8))
    hi = float(anchors.get("audiobox_upper_anchor", 6.2))
    # Cap slightly below studio reference gap if desired; full credit at 95% of studio upper anchor
    target_hi = lo + 0.96 * max(hi - lo, 0.5)
    score = round(9.0 * ramp(raw["composite"], lo, target_hi), 4)
    return {
        "score": score,
        "max_score": 9.0,
        "raw": raw,
        "lower_anchor": lo,
        "upper_anchor": hi,
    }


def eval_structure_and_richness(
    accomp_24k: np.ndarray,
    ref_acc_24k: np.ndarray,
    ref_mix_24k: np.ndarray,
    gt: dict[str, Any],
) -> dict[str, Any]:
    """A2.3 (8.00 pts): Macro energy/texture arc + non-mechanical-loop novelty + pitch/groove richness."""
    sr = 24000
    sections = gt["ref_sections"]

    # 1. Macro 2.0s window energy correlation against reference accompaniment OR full mix arc (2.0 pts)
    win = int(2.0 * sr)
    n_win = min(len(accomp_24k), len(ref_acc_24k), len(ref_mix_24k)) // win
    if n_win < 8:
        return {"score": 0.0, "max_score": 8.0}
    e_sub = np.array([20.0 * math.log10(float(np.sqrt(np.mean(accomp_24k[i * win : (i + 1) * win] ** 2) + 1e-12)) + 1e-12) for i in range(n_win)])
    e_ref_acc = np.array([20.0 * math.log10(float(np.sqrt(np.mean(ref_acc_24k[i * win : (i + 1) * win] ** 2) + 1e-12)) + 1e-12) for i in range(n_win)])
    e_ref_mix = np.array([20.0 * math.log10(float(np.sqrt(np.mean(ref_mix_24k[i * win : (i + 1) * win] ** 2) + 1e-12)) + 1e-12) for i in range(n_win)])
    r_acc = float(np.corrcoef(e_sub, e_ref_acc)[0, 1]) if np.std(e_sub) > 1e-6 and np.std(e_ref_acc) > 1e-6 else 0.0
    r_mix = float(np.corrcoef(e_sub, e_ref_mix)[0, 1]) if np.std(e_sub) > 1e-6 and np.std(e_ref_mix) > 1e-6 else 0.0
    r_energy = max(r_acc, r_mix)
    s_arc_corr = 2.0 * ramp(r_energy, 0.15, 0.70)

    # 2. Section-level dynamic & timbral/onset lift from quiet to build/climax sections (2.0 pts)
    sec_stats = {}
    quiet_rms, high_rms = [], []
    quiet_on, high_on = [], []
    quiet_bw, high_bw = [], []
    oenv_full = librosa.onset.onset_strength(y=accomp_24k, sr=sr, hop_length=512)
    bw_full = librosa.feature.spectral_bandwidth(y=accomp_24k, sr=sr, hop_length=512)[0]
    fps_on = sr / 512.0
    for sec in sections:
        s0, s1 = int(sec["start_s"] * sr), min(len(accomp_24k), int(sec["end_s"] * sr))
        seg = accomp_24k[s0:s1]
        db = 20.0 * math.log10(float(np.sqrt(np.mean(seg ** 2) + 1e-12)) + 1e-12) if len(seg) else -90.0
        o0, o1 = int(sec["start_s"] * fps_on), min(len(oenv_full), int(sec["end_s"] * fps_on))
        om = float(np.mean(oenv_full[o0:o1])) if o1 > o0 else 0.0
        bwm = float(np.mean(bw_full[o0:o1])) if o1 > o0 else 0.0
        sec_stats[sec["id"]] = {
            "rms_db": round(db, 2),
            "onset_mean": round(om, 3),
            "bw_hz": round(bwm, 1),
            "tier": sec["energy_tier"],
        }
        if sec["energy_tier"] == "quiet":
            quiet_rms.append(db)
            quiet_on.append(om)
            quiet_bw.append(bwm)
        elif sec["energy_tier"] in ("build", "climax"):
            high_rms.append(db)
            high_on.append(om)
            high_bw.append(bwm)
    lift_db = (float(np.mean(high_rms)) - float(np.mean(quiet_rms))) if (quiet_rms and high_rms) else 0.0
    onset_ratio = (float(np.mean(high_on)) / max(float(np.mean(quiet_on)), 1e-4)) if (quiet_on and high_on) else 1.0
    bw_ratio = (float(np.mean(high_bw)) / max(float(np.mean(quiet_bw)), 1.0)) if (quiet_bw and high_bw) else 1.0
    s_lift = 2.0 * max(
        ramp(lift_db, 0.2, 2.5),
        0.6 * ramp(lift_db, 0.2, 1.8) + 0.4 * max(ramp(onset_ratio, 1.03, 1.35), ramp(bw_ratio, 1.03, 1.22)),
    )

    # 3. Non-mechanical-loop adjacent 4s block novelty (1.5 pts)
    blk_s = 4.0
    n_blk = int(len(accomp_24k) // (blk_s * sr))
    feats = []
    for k in range(n_blk):
        seg = accomp_24k[int(k * blk_s * sr) : int((k + 1) * blk_s * sr)]
        if len(seg) < sr * 2:
            continue
        ch = librosa.feature.chroma_cqt(y=seg, sr=sr).mean(axis=1)
        mf = librosa.feature.mfcc(y=seg, sr=sr, n_mfcc=8).mean(axis=1)
        v = np.concatenate([ch / (np.linalg.norm(ch) + 1e-8), mf / (np.linalg.norm(mf) + 1e-8)])
        feats.append(v / (np.linalg.norm(v) + 1e-8))
    adj_sims = [float(np.dot(feats[i], feats[i + 1])) for i in range(len(feats) - 1)]
    mean_adj_sim = float(np.mean(adj_sims)) if adj_sims else 1.0
    s_nonloop = 1.5 * (1.0 - ramp(mean_adj_sim, 0.945, 0.988))

    # 4. Pitch-class entropy (MGEval) & dynamic groove complexity (2.5 pts)
    rms_f = librosa.feature.rms(y=accomp_24k, frame_length=2048, hop_length=512)[0]
    active = (20.0 * np.log10(rms_f + 1e-12)) > -45.0
    ch_all = librosa.feature.chroma_cqt(y=accomp_24k, sr=sr, hop_length=512)
    if np.any(active):
        pc = np.mean(ch_all[:, active], axis=1)
        p = pc / (np.sum(pc) + 1e-9)
        h_pc = float(-np.sum(p * np.log2(p + 1e-12)))
    else:
        h_pc = 0.0
    s_entropy = 1.25 * ramp(h_pc, 1.55, 2.70)

    o_iqr = float(np.percentile(oenv_full, 75) - np.percentile(oenv_full, 25))
    o_med = float(np.median(oenv_full)) + 1e-4
    groove_ratio = o_iqr / o_med
    # Penalize pure continuous drone (groove_ratio ~0.1) and sterile flat synth
    s_groove = 1.25 * ramp(groove_ratio, 0.35, 1.35)

    total = round(s_arc_corr + s_lift + s_nonloop + s_entropy + s_groove, 4)
    return {
        "score": total,
        "max_score": 8.0,
        "energy_arc_corr": round(r_energy, 4),
        "climax_vs_quiet_db": round(lift_db, 2),
        "climax_vs_quiet_onset_ratio": round(onset_ratio, 3),
        "high_vs_quiet_bw_ratio": round(bw_ratio, 3),
        "mean_4s_adj_similarity": round(mean_adj_sim, 4),
        "pitch_class_entropy_bits": round(h_pc, 4),
        "onset_iqr_ratio": round(groove_ratio, 4),
        "section_stats": sec_stats,
        "subscores": {
            "arc_corr": round(s_arc_corr, 4),
            "dynamic_lift": round(s_lift, 4),
            "non_loop_novelty": round(s_nonloop, 4),
            "pitch_entropy": round(s_entropy, 4),
            "groove_richness": round(s_groove, 4),
        },
    }


def evaluate_arrangement_and_aesthetics(submission_dir: Path, harmony_compat_pts: float = 10.0) -> dict[str, Any]:
    gt = load_gt()
    anchors = load_anchors()
    mix_48k = decode_audio(submission_dir / "mix.wav", sr=48000, channels=1)
    acc_48k = decode_audio(submission_dir / "accompaniment.wav", sr=48000, channels=1)
    acc_24k = decode_audio(submission_dir / "accompaniment.wav", sr=24000, channels=1)
    ref_acc_24k = decode_audio(REF_DIR / "ref_accompaniment.wav", sr=24000, channels=1)
    ref_mix_24k = decode_audio(REF_DIR / "ref_mix.wav", sr=24000, channels=1)

    a21 = eval_apa(mix_48k, anchors)
    a22 = eval_audiobox(mix_48k, acc_48k, anchors)
    a23 = eval_structure_and_richness(acc_24k, ref_acc_24k, ref_mix_24k, gt)

    # Gate perceptual/timbral APA & Audiobox scores by harmonic compatibility (A1.1 + A1.2a out of 10)
    h_frac = min(1.0, max(0.0, float(harmony_compat_pts) / 6.5))
    harmony_gate = round(0.30 + 0.70 * h_frac, 4)
    a21["raw_score"] = a21["score"]
    a22["raw_score"] = a22["score"]
    a21["score"] = round(a21["raw_score"] * harmony_gate, 4)
    a22["score"] = round(a22["raw_score"] * harmony_gate, 4)

    total = round(a21["score"] + a22["score"] + a23["score"], 4)
    return {
        "axis2_score": total,
        "max_score": 25.0,
        "harmony_gate": harmony_gate,
        "harmony_compat_pts_input": round(float(harmony_compat_pts), 4),
        "a21_apa": a21,
        "a22_audiobox": a22,
        "a23_structure_richness": a23,
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("submission_dir", type=Path)
    args = p.parse_args()
    print(json.dumps(evaluate_arrangement_and_aesthetics(args.submission_dir), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

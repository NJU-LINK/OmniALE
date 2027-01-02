#!/usr/bin/env python3
"""Axis 4 (20 pts): Multi-Scene Pure-Code Visual Craft, DINOv3 Worldbuilding & Cross-Modal AV Sync.

Paper groundings:
- Li et al. (CVPR 2021, AIST++/FACT): BeatAlign Gaussian kernel + 200-shift circular null Z-score for visual motion peaks.
- VeM (Nov 2025) & MUVI (ICLR 2025): Visual scene-cut <-> musical section boundary alignment.
- Code2Video-Compass (arXiv:2610.28416): DINOv3 ViT-B/16 representation for inter-section visual world novelty
  vs intra-section temporal coherence (preventing static single-room stagnation).
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
from pathlib import Path
from typing import Any

import cv2
import librosa
import numpy as np
import timm
import torch
from PIL import Image
from scipy.signal import find_peaks

from eval_utils import band_score, decode_audio, load_gt, ramp

SA_MODEL_REVISION = "c6a5fb7d12bbd3cf3b0079253141c3332aaed7da"
SA_MODEL_NAME = f"hf-hub:timm/vit_base_patch16_dinov3.lvd1689m@{SA_MODEL_REVISION}"
_DINO_CACHE: tuple[Any, Any, torch.device] | None = None


def get_dino():
    global _DINO_CACHE
    if _DINO_CACHE is None:
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        model = timm.create_model(SA_MODEL_NAME, pretrained=True).to(device).eval()
        data_cfg = timm.data.resolve_model_data_config(model)
        transform = timm.data.create_transform(**data_cfg, is_training=False)
        _DINO_CACHE = (model, transform, device)
    return _DINO_CACHE


def extract_video_curves_30fps(mv_path: Path, fps: int = 30, w: int = 240, h: int = 135) -> dict[str, Any]:
    raw = subprocess.check_output([
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(mv_path),
        "-map", "0:v:0", "-vf", f"fps={fps},scale={w}:{h}",
        "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    ])
    n = len(raw) // (w * h * 3)
    frames = np.frombuffer(raw[: n * w * h * 3], dtype=np.uint8).reshape(n, h, w, 3).astype(np.float32)
    abs_diff = np.abs(frames[1:] - frames[:-1])
    l1_diff = np.zeros(n, dtype=np.float32)
    l1_diff[1:] = np.mean(abs_diff, axis=(1, 2, 3))
    diff_p95 = np.zeros(n, dtype=np.float32)
    diff_p95[1:] = np.percentile(np.mean(abs_diff, axis=3), 95, axis=(1, 2))
    # Regional reactivity curves: lower-third lyrics band y in [76%, 98%] & center stage
    y_lo0, y_lo1 = int(0.76 * h), int(0.98 * h)
    yc0, yc1, xc0, xc1 = int(0.22 * h), int(0.78 * h), int(0.18 * w), int(0.82 * w)
    diff_lower = np.zeros(n, dtype=np.float32)
    diff_lower[1:] = np.mean(abs_diff[:, y_lo0:y_lo1, :, :], axis=(1, 2, 3))
    diff_center = np.zeros(n, dtype=np.float32)
    diff_center[1:] = np.percentile(np.mean(abs_diff[:, yc0:yc1, xc0:xc1, :], axis=3), 95, axis=(1, 2))
    lum = np.mean(frames * np.array([0.299, 0.587, 0.114], dtype=np.float32), axis=(1, 2, 3))
    win = max(3, int(fps * 0.4))
    lum_smooth = np.convolve(lum, np.ones(win, dtype=np.float32) / win, mode="same")
    lum_pulse = np.abs(lum - lum_smooth)

    def norm_pos(x: np.ndarray) -> np.ndarray:
        return np.maximum(0.0, (x - float(np.median(x))) / (float(np.std(x)) + 1e-6))

    impulse = 0.55 * norm_pos(l1_diff) + 0.25 * norm_pos(diff_p95) + 0.20 * norm_pos(lum_pulse)

    # 30 fps HSV histogram jump for cut detection + lower-third Sobel edge density
    hists = []
    edge_lower = np.zeros(n, dtype=np.float32)
    for k in range(n):
        hsv = cv2.cvtColor(frames[k].astype(np.uint8), cv2.COLOR_RGB2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256]).flatten()
        hist = hist / (np.sum(hist) + 1e-6)
        hists.append(hist)
        gray_lo = cv2.cvtColor(frames[k, y_lo0:y_lo1].astype(np.uint8), cv2.COLOR_RGB2GRAY)
        gx_lo = cv2.Sobel(gray_lo, cv2.CV_32F, 1, 0, ksize=3)
        gy_lo = cv2.Sobel(gray_lo, cv2.CV_32F, 0, 1, ksize=3)
        edge_lower[k] = float(np.mean(np.hypot(gx_lo, gy_lo) > 28.0))
    hists_arr = np.asarray(hists, dtype=np.float32)
    hsv_jump = np.zeros(n, dtype=np.float32)
    hsv_jump[1:] = 0.5 * np.sum(np.abs(hists_arr[1:] - hists_arr[:-1]), axis=1)

    return {
        "fps": fps,
        "n_frames": n,
        "frames_small": frames,
        "l1_diff": l1_diff,
        "diff_p95": diff_p95,
        "diff_lower": diff_lower,
        "diff_center": diff_center,
        "edge_lower": edge_lower,
        "lum": lum,
        "lum_pulse": lum_pulse,
        "impulse": impulse,
        "hsv_jump": hsv_jump,
    }


def extract_dinov3_1fps(mv_path: Path, sample_fps: float = 1.0) -> tuple[np.ndarray, np.ndarray, list[np.ndarray]]:
    """Extract L2-normalized DINOv3 embeddings and RGB frames at 1 fps."""
    cap = cv2.VideoCapture(str(mv_path))
    fps = float(cap.get(cv2.CAP_PROP_FPS)) or 30.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    step = max(1, int(round(fps / sample_fps)))
    idxs = list(range(step // 2, total, step))
    frames_rgb: list[np.ndarray] = []
    times: list[float] = []
    for idx in idxs:
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, bgr = cap.read()
        if ok:
            frames_rgb.append(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
            times.append(idx / fps)
    cap.release()

    model, transform, device = get_dino()
    tensors = [transform(Image.fromarray(f)) for f in frames_rgb]
    embs = []
    with torch.inference_mode():
        for i in range(0, len(tensors), 16):
            batch = torch.stack(tensors[i : i + 16]).to(device)
            feat = model(batch)
            feat = torch.nn.functional.normalize(feat, p=2, dim=-1)
            embs.append(feat.cpu().numpy())
    emb_arr = np.vstack(embs).astype(np.float64) if embs else np.zeros((0, 768), dtype=np.float64)
    return emb_arr, np.asarray(times, dtype=np.float64), frames_rgb


def _bidir_beat_align(events_a: np.ndarray, events_b: np.ndarray, sigma: float = 0.09) -> float:
    if len(events_a) < 4 or len(events_b) < 4:
        return 0.0
    d_ab = np.min(np.abs(events_a[:, None] - events_b[None, :]), axis=1)
    d_ba = np.min(np.abs(events_b[:, None] - events_a[None, :]), axis=1)
    p = float(np.mean(np.exp(-(d_ab ** 2) / (2.0 * sigma ** 2))))
    r = float(np.mean(np.exp(-(d_ba ** 2) / (2.0 * sigma ** 2))))
    return (2.0 * p * r) / max(p + r, 1e-9)


def eval_visual_beat_sync(vc: dict[str, Any], accomp_24k: np.ndarray, gt: dict[str, Any]) -> dict[str, Any]:
    """A4.1a (4.00 pts): BeatAlign of visual motion peaks + 200-shift null Z-score."""
    fps = int(vc["fps"])
    imp = vc["impulse"]
    n = len(imp)
    ref_beats = np.asarray(gt["ref_beats_s"], dtype=np.float64)

    # Also detect beats/onsets on solver's own accompaniment
    oenv = librosa.onset.onset_strength(y=accomp_24k, sr=24000, hop_length=512)
    _, sub_bframes = librosa.beat.beat_track(onset_envelope=oenv, sr=24000, hop_length=512)
    sub_beats = librosa.frames_to_time(sub_bframes, sr=24000, hop_length=512)

    peaks, _ = find_peaks(imp, prominence=0.16, distance=max(3, int(0.22 * fps)))
    vis_peaks_s = peaks.astype(np.float64) / fps

    ba_ref = _bidir_beat_align(vis_peaks_s, ref_beats, sigma=0.09)
    ba_sub = _bidir_beat_align(vis_peaks_s, sub_beats, sigma=0.09)
    ba_eff = max(ba_ref, 0.90 * ba_sub)

    # 200 circular-shift null test on impulse energy in +-1 frame windows around ref_beats
    beat_idx = np.clip(np.rint(ref_beats * fps).astype(int), 0, n - 1)
    beat_vec = np.zeros(n, dtype=np.float64)
    for bi in beat_idx:
        beat_vec[max(0, bi - 1) : min(n, bi + 2)] = 1.0
    s_real = float(np.mean(imp[beat_vec > 0])) if np.any(beat_vec > 0) else 0.0
    rng = np.random.default_rng(20261129)
    shifts = rng.integers(int(3.0 * fps), max(int(3.0 * fps) + 1, n - int(3.0 * fps)), size=200)
    null_vals = [float(np.mean(np.roll(imp, int(k))[beat_vec > 0])) for k in shifts]
    z_beat = (s_real - float(np.mean(null_vals))) / max(float(np.std(null_vals)), 1e-4)

    score = round(2.0 * ramp(ba_eff, 0.34, 0.68) + 2.0 * ramp(z_beat, 0.5, 2.8), 4)
    return {
        "score": score,
        "max_score": 4.0,
        "visual_peaks_count": int(len(vis_peaks_s)),
        "beat_align_ref": round(ba_ref, 4),
        "beat_align_sub": round(ba_sub, 4),
        "beat_impulse_null_z": round(z_beat, 4),
    }


def eval_vocal_visual_reactivity(vc: dict[str, Any], gt: dict[str, Any], inter_section_dinov3_dist: float = 0.25) -> dict[str, Any]:
    """A4.1b (4.00 pts): Multi-region visual reactivity vs vocal syllable envelope + scene-diversity gate."""
    fps = int(vc["fps"])
    vox_env = np.asarray(gt["vocal_syllable_env_30fps"], dtype=np.float64)
    n = min(len(vox_env), len(vc["diff_p95"]))
    if n < 150:
        return {"score": 0.0, "max_score": 4.0}
    b = vox_env[:n] - np.mean(vox_env[:n])
    nb = float(np.linalg.norm(b))
    if nb < 1e-9:
        return {"score": 0.0, "max_score": 4.0}

    thr_hi = float(np.percentile(vox_env[:n], 70))
    thr_lo = float(np.percentile(vox_env[:n], 25))
    rng = np.random.default_rng(20261130)
    shifts = rng.integers(int(3.0 * fps), max(int(3.0 * fps) + 1, n - int(3.0 * fps)), size=200)

    best_key = (-1.0, -999.0)
    best_raw = 0.0
    best_z = 0.0
    best_r = 0.0
    best_contrast = 1.0
    best_ch = "diff_p95"
    per_ch = {}
    for ch_name in ("diff_p95", "diff_center", "diff_lower", "edge_lower"):
        vis_curve = vc[ch_name][:n].astype(np.float64)
        a = vis_curve - np.mean(vis_curve)
        denom = float(np.linalg.norm(a)) * nb
        if denom < 1e-9:
            per_ch[ch_name] = {"r": 0.0, "z": 0.0, "contrast": 1.0, "raw_score": 0.0}
            continue
        r_real = float(np.dot(a, b) / denom)
        null_r = [float(np.dot(np.roll(a, int(k)), b) / denom) for k in shifts]
        z_vox = (r_real - float(np.mean(null_r))) / max(float(np.std(null_r)), 1e-4)
        act_vis = float(np.mean(vis_curve[vox_env[:n] >= thr_hi]))
        sil_vis = float(np.mean(vis_curve[vox_env[:n] <= thr_lo])) + 1e-4
        contrast = act_vis / sil_vis
        ch_raw = 2.5 * ramp(z_vox, 0.5, 3.0) + 1.5 * ramp(contrast, 1.02, 1.38)
        per_ch[ch_name] = {
            "r": round(r_real, 4),
            "z": round(z_vox, 4),
            "contrast": round(contrast, 4),
            "raw_score": round(ch_raw, 4),
        }
        cand_key = (ch_raw, z_vox)
        if cand_key > best_key:
            best_key = cand_key
            best_raw, best_z, best_r, best_contrast, best_ch = ch_raw, z_vox, r_real, contrast, ch_name

    scene_gate = 0.25 + 0.75 * ramp(inter_section_dinov3_dist, 0.02, 0.14)
    raw_score = best_raw
    score = round(scene_gate * raw_score, 4)
    return {
        "score": score,
        "raw_score": round(raw_score, 4),
        "scene_gate": round(scene_gate, 4),
        "max_score": 4.0,
        "best_channel": best_ch,
        "vocal_vis_corr": round(best_r, 4),
        "vocal_vis_null_z": round(best_z, 4),
        "active_vs_silent_diff_p95_ratio": round(best_contrast, 4),
        "channels": per_ch,
    }


def eval_multiscene_worldbuilding(
    embs: np.ndarray,
    times: np.ndarray,
    vc: dict[str, Any],
    gt: dict[str, Any],
) -> dict[str, Any]:
    """A4.2a (4.00 pts) + A4.2b (3.00 pts): DINOv3 inter-section novelty & VeM cut-boundary alignment."""
    sections = gt["ref_sections"]
    if len(embs) < 12 or len(sections) < 2:
        return {"a42a_score": 0.0, "a42b_score": 0.0, "score": 0.0, "max_score": 7.0}

    centroids = []
    intra_coh = []
    for sec in sections:
        mask = (times >= sec["start_s"]) & (times < sec["end_s"])
        if not np.any(mask):
            continue
        sub = embs[mask]
        mu = np.mean(sub, axis=0)
        mu = mu / max(float(np.linalg.norm(mu)), 1e-9)
        centroids.append(mu)
        intra_coh.append(float(np.mean(sub @ mu)))

    inter_dists = []
    for i in range(len(centroids)):
        for j in range(i + 1, len(centroids)):
            inter_dists.append(1.0 - float(np.dot(centroids[i], centroids[j])))

    mean_inter_dist = float(np.mean(inter_dists)) if inter_dists else 0.0
    mean_intra_coh = float(np.mean(intra_coh)) if intra_coh else 0.0

    # Punish single-room low inter_dist (<0.07) and also punish chaotic strobe (<0.55) or dead static (>0.9985)
    s_inter = 2.5 * ramp(mean_inter_dist, 0.06, 0.24)
    s_intra = 1.5 * band_score(mean_intra_coh, 0.45, 0.72, 0.990, 0.9999)
    a42a = round(s_inter + s_intra, 4)

    # A4.2b: Visual cut <-> section boundary alignment (VeM)
    boundaries = np.array([sec["start_s"] for sec in sections[1:]], dtype=np.float64)
    dino_jump = 1.0 - np.sum(embs[1:] * embs[:-1], axis=1)
    dino_times = 0.5 * (times[1:] + times[:-1])
    fps = int(vc["fps"])
    hsv_jump = vc["hsv_jump"]
    hsv_peaks, _ = find_peaks(hsv_jump, height=max(0.18, float(np.percentile(hsv_jump, 98.5))), distance=max(10, int(1.5 * fps)))
    dino_peaks, _ = find_peaks(dino_jump, height=max(0.12, float(np.percentile(dino_jump, 90))), distance=2)

    cut_candidates = np.sort(np.concatenate([hsv_peaks.astype(np.float64) / fps, dino_times[dino_peaks]]))
    # Merge adjacent detections within 1.0s
    merged_cuts = []
    for t in cut_candidates:
        if not merged_cuts or (t - merged_cuts[-1]) > 1.0:
            merged_cuts.append(float(t))
    cuts_arr = np.asarray(merged_cuts, dtype=np.float64)

    tol = 1.6
    hits = sum(1 for b in boundaries if len(cuts_arr) and np.min(np.abs(cuts_arr - b)) <= tol)
    recall = hits / max(len(boundaries), 1)
    prec = sum(1 for c in cuts_arr if len(boundaries) and np.min(np.abs(boundaries - c)) <= tol) / max(len(cuts_arr), 1)
    f1 = (2 * prec * recall) / max(prec + recall, 1e-9)
    a42b = round(2.0 * recall + 1.0 * f1, 4)

    return {
        "a42a_score": a42a,
        "a42b_score": a42b,
        "score": round(a42a + a42b, 4),
        "max_score": 7.0,
        "inter_section_dinov3_dist": round(mean_inter_dist, 4),
        "intra_section_dinov3_coh": round(mean_intra_coh, 4),
        "target_boundaries_s": [round(float(x), 2) for x in boundaries],
        "detected_visual_cuts_s": [round(float(x), 2) for x in merged_cuts[:20]],
        "boundary_hits": int(hits),
        "boundary_recall": round(recall, 4),
        "cut_f1": round(f1, 4),
    }


def eval_craft_and_hygiene(vc: dict[str, Any], frames_1fps: list[np.ndarray]) -> dict[str, Any]:
    """A4.3 (5.00 pts): Motion band, zero frozen/black runs, and spatial edge/color density."""
    fps = int(vc["fps"])
    l1 = vc["l1_diff"]
    lum = vc["lum"]
    mean_l1 = float(np.mean(l1))

    # Healthy pure-code MV sits in [1.0, 22.0] mean L1 pixel diff
    s_motion = 1.5 * band_score(mean_l1, 0.15, 1.1, 22.0, 42.0)

    def max_run_s(cond: np.ndarray) -> float:
        best = cur = 0
        for flag in cond:
            cur = cur + 1 if flag else 0
            if cur > best:
                best = cur
        return best / fps

    max_frozen = max_run_s(l1 < 0.12)
    max_black = max_run_s(lum < 7.0)
    s_hygiene = 0.75 * (1.0 - ramp(max_frozen, 1.8, 5.0)) + 0.75 * (1.0 - ramp(max_black, 1.0, 3.5))

    # Sample up to 10 evenly spaced 1 fps frames for Sobel edge density & color entropy
    if frames_1fps:
        picks = np.unique(np.linspace(0, len(frames_1fps) - 1, min(10, len(frames_1fps))).astype(int))
        edge_dens = []
        color_ents = []
        for idx in picks:
            rgb = cv2.resize(frames_1fps[idx], (480, 270))
            gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
            gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
            mag = np.sqrt(gx * gx + gy * gy)
            edge_dens.append(float(np.mean(mag > 22.0)))

            # Quantized 4x4x4 RGB color histogram entropy
            q = (rgb // 64).astype(np.int32)
            bins = q[:, :, 0] * 16 + q[:, :, 1] * 4 + q[:, :, 2]
            counts = np.bincount(bins.ravel(), minlength=64).astype(np.float64)
            p = counts / max(float(np.sum(counts)), 1.0)
            p = p[p > 0]
            color_ents.append(float(-np.sum(p * np.log2(p))))
        mean_edge = float(np.mean(edge_dens))
        mean_cent = float(np.mean(color_ents))
    else:
        mean_edge, mean_cent = 0.0, 0.0

    # Bare dark audio spectrum bars have low color entropy (~0.4-1.2) and sparse edges (<0.025)
    s_craft = 1.0 * ramp(mean_edge, 0.02, 0.11) + 1.0 * ramp(mean_cent, 1.0, 3.0)

    total = round(s_motion + s_hygiene + s_craft, 4)
    return {
        "score": total,
        "max_score": 5.0,
        "mean_l1_diff": round(mean_l1, 3),
        "max_frozen_run_s": round(max_frozen, 2),
        "max_black_run_s": round(max_black, 2),
        "mean_sobel_edge_density": round(mean_edge, 4),
        "mean_color_entropy_bits": round(mean_cent, 3),
        "subscores": {"motion": round(s_motion, 4), "hygiene": round(s_hygiene, 4), "visual_craft": round(s_craft, 4)},
    }


def evaluate_video_and_avsync(submission_dir: Path) -> dict[str, Any]:
    gt = load_gt()
    mv_path = submission_dir / "mv.mp4"
    accomp_24k = decode_audio(submission_dir / "accompaniment.wav", sr=24000, channels=1)

    vc = extract_video_curves_30fps(mv_path)
    embs, times, frames_1fps = extract_dinov3_1fps(mv_path)

    a42 = eval_multiscene_worldbuilding(embs, times, vc, gt)
    a41a = eval_visual_beat_sync(vc, accomp_24k, gt)
    a41b = eval_vocal_visual_reactivity(vc, gt, inter_section_dinov3_dist=a42.get("inter_section_dinov3_dist", 0.25))
    a43 = eval_craft_and_hygiene(vc, frames_1fps)

    total = round(a41a["score"] + a41b["score"] + a42["score"] + a43["score"], 4)
    return {
        "axis4_score": total,
        "max_score": 20.0,
        "a41a_visual_beat_sync": a41a,
        "a41b_vocal_reactivity": a41b,
        "a42_multiscene_worldbuilding": a42,
        "a43_craft_hygiene": a43,
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("submission_dir", type=Path)
    args = p.parse_args()
    print(json.dumps(evaluate_video_and_avsync(args.submission_dir), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

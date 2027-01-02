"""Grader for AV-strong, upper-face deidentified dialect localization tasks (v3 & v3_variant_c)."""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import urllib.request
from typing import Any

import numpy as np
from scipy.signal import correlate
from scipy.ndimage import uniform_filter

ROOT = Path(__file__).resolve().parent
COMMON_DIR = ROOT.parents[1] / "common"
for _p in (ROOT, COMMON_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import gemini_judge_client as gjc  # noqa: E402
from grade_case import EvaluationUnavailable, JUDGE_INSTRUCTION, norm, validate_vote  # noqa: E402


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _save(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _norm_dialect(s: str) -> str:
    return re.sub(r"[\s·•\-_/\\()（）:：,，]+", "", str(s or "")).strip()


def _parse_ass_time(ts: str) -> float:
    m = re.match(r"^\s*(\d+):(\d{2}):(\d{2})[.:](\d{2})\s*$", ts)
    if not m:
        raise ValueError(f"Invalid ASS timestamp: {ts!r}")
    h, mi, se, cs = map(int, m.groups())
    return h * 3600.0 + mi * 60.0 + se + cs / 100.0


def _strip_ass_tags(text: str) -> str:
    no_tags = re.sub(r"\{[^}]*\}", "", text)
    return no_tags.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ").strip()


def parse_ass(text: str) -> dict[str, Any]:
    """Parse ASS Script Info, Styles (Alignment, MarginV), and Dialogue events."""
    play_res_x, play_res_y = 384.0, 288.0
    styles: dict[str, dict[str, Any]] = {}
    events: list[dict[str, Any]] = []
    section = ""
    style_cols: list[str] = []
    event_cols: list[str] = []

    for raw_line in text.lstrip("\ufeff").splitlines():
        line = raw_line.strip()
        if not line or line.startswith(";"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line.lower()
            continue
        if section == "[script info]":
            if ":" in line:
                k, v = [p.strip() for p in line.split(":", 1)]
                if k.lower() == "playresx":
                    try:
                        play_res_x = float(v)
                    except ValueError:
                        pass
                elif k.lower() == "playresy":
                    try:
                        play_res_y = float(v)
                    except ValueError:
                        pass
        elif section in ("[v4+ styles]", "[v4 styles]"):
            if line.lower().startswith("format:"):
                style_cols = [c.strip().lower() for c in line.split(":", 1)[1].split(",")]
            elif line.lower().startswith("style:") and style_cols:
                vals = [v.strip() for v in line.split(":", 1)[1].split(",", len(style_cols) - 1)]
                if len(vals) == len(style_cols):
                    row = dict(zip(style_cols, vals))
                    try:
                        align = int(row.get("alignment", "2"))
                    except ValueError:
                        align = 2
                    try:
                        margin_v = int(row.get("marginv", "0"))
                    except ValueError:
                        margin_v = 0
                    styles[row.get("name", "Default")] = {"alignment": align, "margin_v": margin_v}
        elif section == "[events]":
            if line.lower().startswith("format:"):
                event_cols = [c.strip().lower() for c in line.split(":", 1)[1].split(",")]
            elif line.lower().startswith("dialogue:") and event_cols:
                vals = [v.strip() for v in line.split(":", 1)[1].split(",", len(event_cols) - 1)]
                if len(vals) != len(event_cols):
                    continue
                row = dict(zip(event_cols, vals))
                try:
                    start = _parse_ass_time(row["start"])
                    end = _parse_ass_time(row["end"])
                except (KeyError, ValueError):
                    continue
                style_name = row.get("style", "Default")
                raw_text = row.get("text", "")
                style_align = styles.get(style_name, {}).get("alignment", 2)

                an_matches = re.findall(r"\\an([1-9])", raw_text)
                pos_matches = re.findall(r"\\pos\(\s*([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)\s*\)", raw_text)
                eff_zone = "unknown"
                if pos_matches:
                    _, py_str = pos_matches[0]
                    py_scaled = float(py_str) * (540.0 / max(1.0, play_res_y))
                    if py_scaled <= 185.0:
                        eff_zone = "top"
                    elif py_scaled >= 355.0:
                        eff_zone = "bottom"
                    else:
                        eff_zone = "middle"
                else:
                    eff_align = int(an_matches[0]) if an_matches else style_align
                    if eff_align in (7, 8, 9):
                        eff_zone = "top"
                    elif eff_align in (1, 2, 3):
                        eff_zone = "bottom"
                    elif eff_align in (4, 5, 6):
                        eff_zone = "middle"

                clean_text = _strip_ass_tags(raw_text)
                events.append({
                    "id": len(events) + 1,
                    "start": start,
                    "end": end,
                    "style": style_name,
                    "raw_text": raw_text,
                    "text": clean_text,
                    "zone": eff_zone,
                    "effective_align": int(an_matches[0]) if an_matches else style_align,
                })

    events.sort(key=lambda e: (e["start"], e["end"]))
    for idx, ev in enumerate(events, 1):
        ev["id"] = idx
    return {"play_res_x": play_res_x, "play_res_y": play_res_y, "styles": styles, "events": events}


def _decode_midpoint_frames(video_path: Path, frame_indices: list[int], width: int = 960, height: int = 540) -> list[np.ndarray]:
    if not video_path.exists():
        return []
    expr = "+".join(f"eq(n\\,{idx})" for idx in frame_indices)
    cmd = [
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(video_path),
        "-an", "-sn", "-vf", f"fps=25,scale={width}:{height},select='{expr}'",
        "-vsync", "0", "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1",
    ]
    try:
        raw = subprocess.check_output(cmd, stderr=subprocess.PIPE)
    except (OSError, subprocess.CalledProcessError):
        return []
    frame_bytes = width * height
    n = len(raw) // frame_bytes
    arr = np.frombuffer(raw[: n * frame_bytes], dtype=np.uint8).reshape(n, height, width).astype(np.float64)
    return [arr[i] for i in range(n)]


def _ssim(img1: np.ndarray, img2: np.ndarray) -> float:
    c1 = (0.01 * 255.0) ** 2
    c2 = (0.03 * 255.0) ** 2
    mu1 = uniform_filter(img1, size=11)
    mu2 = uniform_filter(img2, size=11)
    mu1_sq = mu1 * mu1
    mu2_sq = mu2 * mu2
    mu12 = mu1 * mu2
    sig1_sq = np.maximum(0.0, uniform_filter(img1 * img1, size=11) - mu1_sq)
    sig2_sq = np.maximum(0.0, uniform_filter(img2 * img2, size=11) - mu2_sq)
    sig12 = uniform_filter(img1 * img2, size=11) - mu12
    num = (2.0 * mu12 + c1) * (2.0 * sig12 + c2)
    den = (mu1_sq + mu2_sq + c1) * (sig1_sq + sig2_sq + c2)
    return float(np.mean(num / den))


def _decode_audio_16k(path: Path) -> np.ndarray:
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-vn", "-sn", "-ac", "1", "-ar", "16000", "-f", "f32le", "pipe:1"]
    try:
        raw = subprocess.check_output(cmd, stderr=subprocess.PIPE)
        return np.frombuffer(raw, dtype="<f4").copy()
    except (OSError, subprocess.CalledProcessError):
        return np.array([], dtype=np.float32)


def _ffprobe(path: Path) -> dict[str, Any] | None:
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
            stderr=subprocess.PIPE,
        )
        return json.loads(out)
    except (OSError, ValueError, subprocess.CalledProcessError):
        return None


def _f1(tp: float, pred_n: int, gt_n: int) -> float:
    if pred_n + gt_n == 0:
        return 1.0
    return float(2.0 * tp / (pred_n + gt_n))


def _measure_waveform_shot(clean_16k: np.ndarray, hyp_16k: np.ndarray, shot: dict[str, Any]) -> dict[str, Any]:
    sr = 16000
    s0 = int(round(shot["start"] * sr))
    s1 = int(round(shot["end"] * sr))
    if s1 <= s0 or len(hyp_16k) < s0 + sr // 2 or len(clean_16k) < s1:
        return {"peak_corr": 0.0, "residual_lag_sec": 9.99, "score": 0.0, "env_corr": 0.0}

    ref_shot = clean_16k[s0:s1].astype(np.float64)
    hyp_end = min(len(hyp_16k), s1)
    hyp_shot = hyp_16k[s0:hyp_end].astype(np.float64)
    if len(hyp_shot) < len(ref_shot):
        hyp_shot = np.pad(hyp_shot, (0, len(ref_shot) - len(hyp_shot)))

    sw0, sw1 = shot.get("speech_window_local", [0.2, max(0.5, shot["end"] - shot["start"] - 0.2)])
    i0 = max(0, int(round((sw0 - 0.15) * sr)))
    i1 = min(len(ref_shot), int(round((sw1 + 0.15) * sr)))
    if i1 - i0 < int(0.4 * sr):
        i0, i1 = 0, len(ref_shot)

    tmpl = ref_shot[i0:i1]
    tmpl_zm = tmpl - np.mean(tmpl)
    tmpl_norm = float(np.sqrt(np.sum(tmpl_zm ** 2)))
    if tmpl_norm < 1e-6:
        return {"peak_corr": 0.0, "residual_lag_sec": 9.99, "score": 0.0, "env_corr": 0.0}

    max_lag = int(1.50 * sr)
    # Pad hyp_shot on left/right so valid lag range covers [i0 - max_lag, i0 + max_lag]
    pad_l = max_lag
    pad_r = max_lag
    hyp_pad = np.pad(hyp_shot, (pad_l, pad_r))
    start_idx = pad_l + i0 - max_lag
    end_idx = pad_l + i0 + max_lag + len(tmpl)
    hyp_search = hyp_pad[start_idx:end_idx]

    m = len(tmpl)
    # Cross term via FFT correlate: out[k] = sum(hyp_search[k : k+m] * tmpl_zm)
    cross = correlate(hyp_search, tmpl_zm, mode="valid", method="fft")
    cs1 = np.concatenate([[0.0], np.cumsum(hyp_search)])
    cs2 = np.concatenate([[0.0], np.cumsum(hyp_search ** 2)])
    win_sum = cs1[m:] - cs1[:-m]
    win_sq = cs2[m:] - cs2[:-m]
    win_var = np.maximum(1e-12, win_sq - (win_sum ** 2) / m)
    corrs = cross / (np.sqrt(win_var) * tmpl_norm + 1e-12)

    best_k = int(np.argmax(corrs))
    peak_corr = float(corrs[best_k])
    lag_samples = best_k - max_lag  # >0 => hyp speech occurs LATER than ref
    res_lag = lag_samples / float(sr)

    # Also compute 50 Hz envelope correlation at best_lag as secondary diagnostic
    hop = 320
    nb = len(tmpl) // hop
    if nb >= 5:
        r_e = np.sqrt(np.mean(tmpl[: nb * hop].reshape(nb, hop) ** 2, axis=1))
        hs = hyp_search[best_k : best_k + nb * hop]
        h_e = np.sqrt(np.mean(hs.reshape(nb, hop) ** 2, axis=1))
        r_n = (r_e - np.mean(r_e)) / (np.std(r_e) + 1e-8)
        h_n = (h_e - np.mean(h_e)) / (np.std(h_e) + 1e-8)
        env_corr = float(np.mean(r_n * h_n))
    else:
        env_corr = 0.0

    if peak_corr < 0.55:
        score = 0.0
    else:
        err = abs(res_lag)
        if err <= 0.12:
            score = 1.0
        elif err < 0.30:
            score = (0.30 - err) / 0.18
        else:
            score = 0.0
    return {
        "peak_corr": round(peak_corr, 4),
        "residual_lag_sec": round(res_lag, 4),
        "env_corr": round(env_corr, 4),
        "score": round(score, 4),
    }


def _call_judge_configured(gold: list[dict[str, Any]], candidates: dict[str, str], out: Path, model: str, effort: str, force: bool = False) -> list[dict[str, Any]]:
    input_data = [
        {"segment_id": g["segment_id"], "source": g.get("source"), "atoms": g["atoms"], "candidate_subtitle": candidates[g["segment_id"]]}
        for g in gold
    ]
    prompt = JUDGE_INSTRUCTION + "\nData to grade:\n" + json.dumps(input_data, ensure_ascii=False)
    out.mkdir(parents=True, exist_ok=True)
    (out / "prompt.txt").write_text(prompt, encoding="utf-8")
    for attempt in range(1, 4):
        folder = out / f"format-attempt-{attempt}"
        raw = gjc.call_text(prompt, folder, expect_json=True, thinking_level="HIGH", force=force)
        try:
            return validate_vote(raw, gold, candidates)
        except (KeyError, TypeError, EvaluationUnavailable) as err:
            _save(folder / "validation-error.json", {"error": str(err)})
    raise EvaluationUnavailable("No valid full semantic vote; no score")


def _mock_semantic_rows(gold: list[dict[str, Any]], candidates: dict[str, str], mode: str) -> list[dict[str, Any]]:
    rows = []
    for seg in gold:
        sid = seg["segment_id"]
        n_atoms = len(seg["atoms"])
        if mode == "oracle" and norm(candidates.get(sid, "")):
            f1 = 1.0
            tp = float(n_atoms)
        else:
            f1 = 0.0
            tp = 0.0
        rows.append({
            "segment_id": sid,
            "dialect": seg["dialect"],
            "gold_count": n_atoms,
            "true_positive": tp,
            "false_positive": 0,
            "semantic_f1": f1,
            "judgment": {"mock": mode},
            "candidate": candidates.get(sid, ""),
        })
    return rows


def grade(
    truth_path: Path,
    clean_audio_path: Path,
    rough_video_path: Path,
    output_dir: Path,
    result_json: Path,
    mock_semantic: str | None = None,
    judge_model: str = "gemini-helium",
    judge_effort: str = "HIGH",
) -> dict[str, Any]:
    truth = json.loads(truth_path.read_text(encoding="utf-8"))
    gold: list[dict[str, Any]] = truth["segments"]
    n_shots = len(gold)

    mkv_path = output_dir / "repaired_subtitled.mkv"
    ass_path = output_dir / "zh-CN.ass"
    seg_path = output_dir / "segments.json"
    qc_path = output_dir / "qc_report.json"

    # ---------- Read deliverables ----------
    ass_parsed = parse_ass(ass_path.read_text(encoding="utf-8-sig", errors="replace")) if ass_path.is_file() else {"events": [], "styles": {}, "play_res_x": 384.0, "play_res_y": 288.0}
    cues = ass_parsed["events"]
    try:
        seg_data = json.loads(seg_path.read_text(encoding="utf-8-sig")) if seg_path.is_file() else {}
        seg_rows = seg_data.get("segments", []) if isinstance(seg_data, dict) else []
    except (OSError, ValueError):
        seg_rows = []
    try:
        qc_data = json.loads(qc_path.read_text(encoding="utf-8-sig")) if qc_path.is_file() else {}
        qc_shots = qc_data.get("shots", []) if isinstance(qc_data, dict) else []
    except (OSError, ValueError):
        qc_shots = []

    probe = _ffprobe(mkv_path) if mkv_path.is_file() else None
    streams = probe.get("streams", []) if probe else []
    v_streams = [s for s in streams if s.get("codec_type") == "video"]
    a_streams = [s for s in streams if s.get("codec_type") == "audio"]
    s_streams = [s for s in streams if s.get("codec_type") == "subtitle"]

    # ---------- Decode audio & visual midpoints ----------
    rep_16k = _decode_audio_16k(mkv_path) if mkv_path.is_file() else np.array([], dtype=np.float32)
    clean_16k = _decode_audio_16k(clean_audio_path)
    audio_rms = float(np.sqrt(np.mean(rep_16k ** 2))) if len(rep_16k) > 0 else 0.0

    mid_indices: list[int] = []
    f_cur = 0
    for g in gold:
        nf = int(g.get("n_frames", round((g["end"] - g["start"]) * 25.0)))
        mid_indices.append(f_cur + nf // 2)
        f_cur += nf
    ref_mids = _decode_midpoint_frames(rough_video_path, mid_indices)
    hyp_mids = _decode_midpoint_frames(mkv_path, mid_indices) if mkv_path.is_file() else []
    if len(ref_mids) == n_shots and len(hyp_mids) == n_shots:
        shot_ssims = [_ssim(r, h) for r, h in zip(ref_mids, hyp_mids)]
        mean_ssim = float(np.mean(shot_ssims))
    else:
        shot_ssims = []
        mean_ssim = 0.0

    mkv_dur = float(probe.get("format", {}).get("duration", 0.0)) if probe else 0.0
    if mkv_dur <= 0.0 and v_streams:
        try:
            mkv_dur = float(v_streams[0].get("duration", 0.0))
        except (TypeError, ValueError):
            mkv_dur = 0.0

    # ---------- Hard Gate ----------
    has_v = bool(v_streams and int(v_streams[0].get("width", 0)) == 960 and int(v_streams[0].get("height", 0)) == 540)
    has_a = bool(a_streams and audio_rms >= 0.005)
    has_s = bool(
        s_streams and any(
            str(s.get("tags", {}).get("language", "")).lower() in {"zho", "chi", "zh"}
            or str(s.get("codec_name", "")).lower() == "ass"
            for s in s_streams
        )
    )
    dur_ok = abs(mkv_dur - float(truth["duration"])) <= 0.50
    files_ok = bool(cues) and bool(seg_rows) and bool(qc_shots)
    ssim_ok = mean_ssim >= 0.94

    hard_gate = {
        "mkv_exists": mkv_path.is_file(),
        "video_960x540": has_v,
        "duration_ok": dur_ok,
        "mkv_duration_sec": round(mkv_dur, 3),
        "audio_non_silent": has_a,
        "audio_rms": round(audio_rms, 5),
        "subtitle_stream_present": has_s,
        "mean_ssim": round(mean_ssim, 4),
        "ssim_ok": ssim_ok,
        "deliverables_parseable": files_ok,
    }
    hard_gate_ok = all([
        hard_gate["mkv_exists"], has_v, dur_ok, has_a, has_s, ssim_ok, files_ok
    ])

    # ---------- Match qc_report shots to GT shots ----------
    qc_by_id: dict[str, dict[str, Any]] = {}
    for row in qc_shots:
        if isinstance(row, dict) and row.get("segment_id"):
            qc_by_id.setdefault(str(row["segment_id"]), row)

    matched_qc: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    for idx, g in enumerate(gold):
        sid = g["segment_id"]
        if sid in qc_by_id:
            matched_qc.append((g, qc_by_id[sid]))
        elif idx < len(qc_shots) and isinstance(qc_shots[idx], dict):
            matched_qc.append((g, qc_shots[idx]))
        else:
            matched_qc.append((g, None))

    # ---------- Axis 1: Visual Structure, Slate OCR & Broadcast Safe-Zone (15.0 pts) ----------
    shot_slate_pts = 0.0
    l3_tp = l3_pred = l3_gt = 0
    for g, pred in matched_qc:
        if g["has_lower_third"]:
            l3_gt += 1
        if not pred:
            continue
        if bool(pred.get("has_lower_third")):
            l3_pred += 1
            if g["has_lower_third"]:
                l3_tp += 1
        try:
            ps = float(pred.get("start", -99.0))
            pe = float(pred.get("end", -99.0))
        except (TypeError, ValueError):
            ps, pe = -99.0, -99.0
        if abs(ps - g["start"]) <= 0.25 and abs(pe - g["end"]) <= 0.25:
            shot_slate_pts += 0.50
        if str(pred.get("segment_id", "")) == g["segment_id"]:
            shot_slate_pts += 0.25
        if _norm_dialect(pred.get("dialect", "")) == _norm_dialect(g["dialect"]):
            shot_slate_pts += 0.25

    shot_slate_score = 5.0 * (shot_slate_pts / float(n_shots))
    l3_f1 = _f1(l3_tp, l3_pred, l3_gt)
    lower_third_score = 5.0 * l3_f1

    # Map ASS cues to GT host shot by max temporal overlap (>0.05s)
    cues_by_shot: dict[str, list[dict[str, Any]]] = defaultdict(list)
    cue_host: dict[int, dict[str, Any] | None] = {}
    for c in cues:
        best_g = None
        best_ov = 0.05
        for g in gold:
            ov = min(c["end"], g["end"]) - max(c["start"], g["start"])
            if ov > best_ov:
                best_ov = ov
                best_g = g
        cue_host[c["id"]] = best_g
        if best_g is not None:
            cues_by_shot[best_g["segment_id"]].append(c)

    safe_zone_per_shot: list[float] = []
    snapped_cues = 0
    readable_cues = 0
    non_overlap_flags = [
        (i == len(cues) - 1 or cues[i]["end"] <= cues[i + 1]["start"] + 0.005)
        for i in range(len(cues))
    ]
    for g in gold:
        scues = cues_by_shot.get(g["segment_id"], [])
        if not scues:
            safe_zone_per_shot.append(0.0)
            continue
        wanted_zone = "top" if g["has_lower_third"] else "bottom"
        ok = sum(1 for c in scues if c["zone"] == wanted_zone)
        safe_zone_per_shot.append(ok / float(len(scues)))

    for idx_c, c in enumerate(cues):
        host = cue_host[c["id"]]
        if host is not None and c["start"] >= host["start"] - 0.12 and c["end"] <= host["end"] + 0.12:
            snapped_cues += 1
        lines = [ln for ln in c["text"].splitlines() if ln.strip()]
        chars = len(norm(c["text"]))
        dur = c["end"] - c["start"]
        if (
            1 <= len(lines) <= 2
            and all(len(norm(ln)) <= 22 for ln in lines)
            and dur > 0.0
            and (chars / dur) <= 9.5
            and non_overlap_flags[idx_c]
        ):
            readable_cues += 1

    cov_frac = len(cues_by_shot) / float(n_shots)
    safe_zone_score = 3.0 * (sum(safe_zone_per_shot) / float(n_shots))
    snap_score = 1.0 * ((snapped_cues / float(len(cues))) * cov_frac if cues else 0.0)
    read_score = 1.0 * ((readable_cues / float(len(cues))) * cov_frac if cues else 0.0)
    ass_layout_score = safe_zone_score + snap_score + read_score
    axis1_score = shot_slate_score + lower_third_score + ass_layout_score

    # ---------- Axis 2: AV Fault Diagnosis & Acoustic Repair (30.0 pts) ----------
    drift_tp = 0
    drift_gt = sum(1 for g in gold if g["fault_type"] == "lip_sync_drift")
    drift_pred = sum(
        1 for row in qc_shots if isinstance(row, dict) and row.get("fault_type") == "lip_sync_drift"
    )
    for g, pred in matched_qc:
        if pred and g["fault_type"] == "lip_sync_drift" and pred.get("fault_type") == "lip_sync_drift":
            try:
                off = float(pred.get("audio_offset_sec", 999.0))
                if abs(off - float(g["audio_offset_sec"])) <= 0.20:
                    drift_tp += 1
            except (TypeError, ValueError):
                pass
    drift_f1 = _f1(drift_tp, drift_pred, drift_gt)
    drift_diag_score = 6.0 * drift_f1

    gt_pairs = {
        frozenset((g["segment_id"], str(g["swapped_with_segment_id"])))
        for g in gold
        if g["fault_type"] == "audio_swap" and g.get("swapped_with_segment_id")
    }
    pred_pairs = {
        frozenset((str(row.get("segment_id")), str(row.get("swapped_with_segment_id"))))
        for row in qc_shots
        if isinstance(row, dict)
        and row.get("fault_type") == "audio_swap"
        and row.get("segment_id")
        and row.get("swapped_with_segment_id")
        and str(row.get("segment_id")) != str(row.get("swapped_with_segment_id"))
    }
    swap_tp = len(gt_pairs & pred_pairs)
    swap_f1 = _f1(swap_tp, len(pred_pairs), len(gt_pairs))
    swap_diag_score = 4.0 * swap_f1

    cat_scores: dict[str, list[float]] = {"lip_sync_drift": [], "audio_swap": [], "clean": []}
    acoustic_details: list[dict[str, Any]] = []
    for g in gold:
        m = _measure_waveform_shot(clean_16k, rep_16k, g)
        cat_scores[g["fault_type"]].append(m["score"])
        acoustic_details.append({"segment_id": g["segment_id"], "fault_type": g["fault_type"], **m})

    drift_rep_score = 10.0 * (sum(cat_scores["lip_sync_drift"]) / len(cat_scores["lip_sync_drift"]))
    swap_rep_score = 6.0 * (sum(cat_scores["audio_swap"]) / len(cat_scores["audio_swap"]))
    clean_rep_score = 4.0 * (sum(cat_scores["clean"]) / len(cat_scores["clean"]))
    acoustic_repair_score = drift_rep_score + swap_rep_score + clean_rep_score
    axis2_score = drift_diag_score + swap_diag_score + acoustic_repair_score

    # ---------- Axis 3: Dialect Semantic Understanding (50.0 pts) ----------
    by_id = {c["id"]: c for c in cues}
    mapped_dict = {
        str(r.get("segment_id")): r.get("cue_ids", [])
        for r in seg_rows
        if isinstance(r, dict) and r.get("segment_id")
    }
    candidates: dict[str, str] = {}
    for g in gold:
        sid = g["segment_id"]
        declared = mapped_dict.get(sid, [])
        if isinstance(declared, list) and declared and all(type(cid) is int and cid in by_id for cid in declared):
            picked = [by_id[cid] for cid in declared]
        else:
            picked = cues_by_shot.get(sid, [])
        candidates[sid] = "\n".join(c["text"] for c in picked)

    if mock_semantic:
        sem_rows = _mock_semantic_rows(gold, candidates, mock_semantic)
        judge_used = f"mock:{mock_semantic}"
        effort_used = "mock"
    else:
        sem_rows = _call_judge_configured(gold, candidates, result_json.parent / "judge", judge_model, judge_effort)
        judge_used = judge_model
        effort_used = judge_effort

    by_dialect_vals: dict[str, list[float]] = defaultdict(list)
    for row in sem_rows:
        by_dialect_vals[row["dialect"]].append(row["semantic_f1"])
    by_dialect = {d: sum(xs) / len(xs) for d, xs in by_dialect_vals.items()}
    axis3_score = 50.0 * (sum(by_dialect.values()) / len(by_dialect))

    # ---------- Axis 4: Packaging & Technical Hygiene (5.0 pts) ----------
    all_refs = [cid for vals in mapped_dict.values() if isinstance(vals, list) for cid in vals]
    cue_ids = [c["id"] for c in cues]
    valid_ass = bool(cues) and all(c["end"] > c["start"] >= 0.0 for c in cues)
    valid_map = (
        set(mapped_dict) == {g["segment_id"] for g in gold}
        and sorted(all_refs) == sorted(cue_ids)
        and len(all_refs) == len(set(all_refs))
    )
    req_qc_keys = {"segment_id", "dialect", "start", "end", "has_lower_third", "fault_type", "audio_offset_sec", "swapped_with_segment_id"}
    valid_qc = (
        len(qc_shots) == n_shots
        and all(isinstance(r, dict) and req_qc_keys.issubset(r.keys()) for r in qc_shots)
    )
    p4_files = 1.0 if (valid_ass and valid_map and valid_qc) else 0.0

    is_mkv = bool(probe and "matroska" in str(probe.get("format", {}).get("format_name", "")).lower())
    v_ok = bool(v_streams and int(v_streams[0].get("width", 0)) == 960 and int(v_streams[0].get("height", 0)) == 540)
    a_ok = bool(a_streams and int(a_streams[0].get("channels", 0)) == 1 and int(a_streams[0].get("sample_rate", 0)) == 48000)
    s_ok = bool(s_streams and any(str(s.get("tags", {}).get("language", "")).lower() in {"zho", "chi", "zh"} for s in s_streams) and any(str(s.get("codec_name", "")).lower() == "ass" for s in s_streams))
    p4_mkv = 1.0 if (is_mkv and v_ok and a_ok and s_ok) else 0.0

    if mean_ssim >= 0.95:
        p4_ssim = 2.0
    elif mean_ssim > 0.90:
        p4_ssim = 2.0 * (mean_ssim - 0.90) / 0.05
    else:
        p4_ssim = 0.0

    p4_sub_match = 0.0
    if mkv_path.is_file() and s_streams and cues:
        try:
            ext_ass = subprocess.check_output(
                ["ffmpeg", "-nostdin", "-v", "error", "-i", str(mkv_path), "-map", "0:s:0", "-f", "ass", "-"],
                encoding="utf-8", errors="replace", stderr=subprocess.PIPE,
            )
            ext_cues = parse_ass(ext_ass)["events"]
            if len(ext_cues) == len(cues):
                matched_ev = sum(
                    1
                    for a, b in zip(cues, ext_cues)
                    if norm(a["text"]) == norm(b["text"]) and abs(a["start"] - b["start"]) <= 0.05 and abs(a["end"] - b["end"]) <= 0.05
                )
                if matched_ev / float(len(cues)) >= 0.98:
                    p4_sub_match = 1.0
        except (OSError, subprocess.CalledProcessError):
            pass

    axis4_score = p4_files + p4_mkv + p4_ssim + p4_sub_match

    ungated_total = axis1_score + axis2_score + axis3_score + axis4_score
    total_score = ungated_total if hard_gate_ok else 0.0
    passed = bool(
        hard_gate_ok
        and axis1_score >= 12.0
        and axis2_score >= 22.0
        and axis3_score >= 35.0
        and total_score >= 75.0
    )

    result = {
        "material_version": truth.get("version"),
        "rubric_version": "v3-av-strong-r1",
        "score": round(total_score, 4),
        "ungated_total": round(ungated_total, 4),
        "passed": passed,
        "hard_gate_ok": hard_gate_ok,
        "hard_gate": hard_gate,
        "axes": {
            "axis1_visual_ass": round(axis1_score, 4),
            "axis2_av_repair": round(axis2_score, 4),
            "axis3_semantic": round(axis3_score, 4),
            "axis4_packaging": round(axis4_score, 4),
        },
        "axis1_breakdown": {
            "shot_slate_score": round(shot_slate_score, 4),
            "lower_third_f1": round(l3_f1, 4),
            "lower_third_score": round(lower_third_score, 4),
            "ass_layout_score": round(ass_layout_score, 4),
            "safe_zone_score": round(safe_zone_score, 4),
            "snap_score": round(snap_score, 4),
            "readability_score": round(read_score, 4),
            "cue_count": len(cues),
            "shots_covered": len(cues_by_shot),
        },
        "axis2_breakdown": {
            "drift_f1": round(drift_f1, 4),
            "drift_tp": drift_tp,
            "drift_pred": drift_pred,
            "drift_gt": drift_gt,
            "drift_diag_score": round(drift_diag_score, 4),
            "swap_f1": round(swap_f1, 4),
            "swap_tp": swap_tp,
            "swap_pred": len(pred_pairs),
            "swap_gt": len(gt_pairs),
            "swap_diag_score": round(swap_diag_score, 4),
            "acoustic_repair_score": round(acoustic_repair_score, 4),
            "drift_repair_score": round(drift_rep_score, 4),
            "swap_repair_score": round(swap_rep_score, 4),
            "clean_repair_score": round(clean_rep_score, 4),
            "shots": acoustic_details,
        },
        "semantic_by_dialect": {d: round(v, 4) for d, v in by_dialect.items()},
        "axis4_breakdown": {
            "files_valid": p4_files,
            "mkv_valid": p4_mkv,
            "visual_ssim_score": round(p4_ssim, 4),
            "mean_ssim": round(mean_ssim, 4),
            "sub_match": p4_sub_match,
        },
        "rows": sem_rows,
        "judge": judge_used,
        "judge_effort": effort_used,
        "judge_rounds": 1,
        "truth_sha256": _sha256(truth_path),
        "grader_sha256": _sha256(Path(__file__)),
        "scored_at": datetime.now(timezone.utc).isoformat(),
    }
    _save(result_json, result)
    return result

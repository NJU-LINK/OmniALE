"""v14_trapped_ncp_v2 Evaluator: Shot-Precise Narration-Conditioned Production (NCP).

Implements AgentDirector multiplicative scoring S = C * V * Q:
  - Completeness Gate C in {0.0, 0.6, 1.0} (zero free additive points)
  - Deterministic Verification Multiplier V = 0.65 * v_str + 0.35 * m in [0, 1]:
      * v_str = 0.45 * v_script (normalized verbatim Chinese script match)
              + 0.35 * v_oa (faster-whisper small.en recall on all 6 original-audio windows)
              + 0.20 * v_map (mapped segment coverage, speed ratio sanity [0.60, 1.65], OpenCV frame honesty)
      * m     = 0.25 * (lufs + subtitle + pacing + speech_cpm[200..460])
  - Pure Multimodal Quality Q in [0, 100]:
      * q_loc_50 (50 pts): Deterministic Per-Segment Shot Localization across all 42 atomic beats
                           (AgentDirector Eq. 13-16: 0.5*IoR + 0.3*IoU + 0.2*h_tol)
      * q_con_30 (30 pts): Strict 3-in-1 Blind-Visual Realization across ~55s muted-cropped windows
                           (AgentDirector Eq. 17: visual_coverage AND no_padding_or_wrong_shot AND temporal_sync <= 2.0s)
      * q_prod_20 (20 pts): Holistic Audiovisual Editing & Mix Craft (4 aspects x 5 pts on 4-level scale)

IMPORTANT: Imports scheme_c_eval_lib.py without modifying it.
"""
import argparse
import concurrent.futures
import json
import re
import subprocess
from difflib import SequenceMatcher
from pathlib import Path

import cv2
import numpy as np

from scheme_c_eval_lib import save_json, sha256
from check_commission_delivery import check as check_delivery
from check_delivery_v4 import rows_from_file
from scheme_c_eval_lib import (
    QWEN_MODEL,
    ROOT,
    call_qwen_omni,
    clean_zh_text,
    english_word_recall,
    evaluate_media_compliance,
    linear_band_score,
    make_av_clip_omni,
    parse_srt,
    score_interval_match,
    transcribe_window_english,
)

RUBRIC_VERSION = "commentary-v14v2-trapped-ncp-mult-CVQ-loc50-bin30-prod20"

BLIND_VISUAL_PROMPT = """You will view a muted film-commentary clip with the bottom 22% subtitle area cropped out, corresponding to final-video interval [{s:.1f}s, {e:.1f}s] (00:00 in this clip corresponds to {s:.1f}s in the final video).
Rely strictly on what is visible in the video frames to objectively log, shot by shot, the visible people, visible English text/signs/newspaper headlines, props, and concrete actions (never hallucinate unshown actions or text).
Return a strictly valid JSON object:
{{
  "window": [{s:.1f}, {e:.1f}],
  "shots": [
    {{
      "out_start_s": {s:.1f},
      "out_end_s": {s_plus:.1f},
      "people_and_clothing": "visible people appearance and clothing",
      "setting_and_objects": "visible setting, signs/stamps/newspaper text, and handheld objects",
      "exact_visible_action": "concrete physical actions and facial expressions actually shown"
    }}
  ]
}}"""

NCP_STRICT_3IN1_PROMPT = """You are an extremely strict professional film editing director auditing a Narrative Commentary Production (NCP) output interval [{s:.1f}s, {e:.1f}s] (00:00 in this clip corresponds to {s:.1f}s in the final video) under the AgentDirector strict 3-in-1 binary standard.
Attached below are: (1) an independent muted, subtitle-cropped Objective Blind Visual Shot Log; and (2) the target final-script segments and visual verification criteria falling in this window.

### Objective Blind Visual Shot Log:
{blind_json}

### Target Final-Script Segments for This Window (output spans and visual check targets):
{segments_json}

Strictly audit EVERY `segment_id` in the list above (include every ID with no omissions) using both the actual audio you hear in this clip and the Objective Blind Visual Shot Log, and assign three strict boolean verdicts (`true` or `false`; err on the side of strictness):
1. `visual_coverage`: Do the key people, specific micro-actions, designated props, or text signs specified in `visual_check_target` actually appear in the blind muted footage during `[expected_output_span]`? (If the blind visual log does not show that action/prop, you MUST answer `false`.)
2. `no_padding_or_wrong_shot`: Is the segment free of misidentified characters, filler dialogue/empty shots or unrelated scenes used as padding, wrong scenes, or inverted shot order?
3. `temporal_sync`: Does the corresponding visual action or designated original dialogue appear synchronized with that segment's narration/original audio within `[expected_output_span]` (action onset offset <= 2.0 seconds; for `original_audio` segments, the original English speech must be clear and complete with zero overlapping Chinese narration)?

Return a strictly valid JSON object:
{{
  "window": [{s:.1f}, {e:.1f}],
  "segment_verdicts": [
    {{
      "segment_id": "S01",
      "out_start_s": {s:.1f},
      "out_end_s": {s_plus:.1f},
      "actual_screen_action": "brief description of what is actually shown on screen in this segment",
      "visual_coverage": true,
      "no_padding_or_wrong_shot": true,
      "temporal_sync": true,
      "evidence_note": "concrete verification evidence with final-video timestamps"
    }}
  ]
}}"""

NCP_PROD_PROMPT = """You are a senior film editing director. Based on the attached full-film preview with audio and the preceding per-segment localization and 3-in-1 audit summary, strictly grade this Narrative Commentary Production (NCP) video across 4 audiovisual production quality dimensions on a 4-level integer scale (`level` in `1, 2, 3, 4`, mapping to 0, 1/3, 2/3, 1 of full credit):
- `P1` Audio Ducking & Original-Audio Window Transitions (5.0 pts): Is underlying English source dialogue cleanly ducked during Chinese voiceover with zero clash, and do all 6 `original_audio` windows enter and exit cleanly without clipping/truncation?
- `P2` Visual Editing Momentum & Shot Cutting Rhythm (5.0 pts): Are cuts crisp and aligned with action beats without sluggish pacing, jarring jump cuts, or mechanical uniform durations?
- `P3` Chinese Voiceover Pacing & Noir Suspense Expressiveness (5.0 pts): Do narration phrasing, pauses, stress, and tension fit a 1949 film noir crime thriller (flat, routine AI TTS must NOT receive level 4)?
- `P4` Dual-Layer Subtitle Legibility, Styling & Layout (5.0 pts): Are narration subtitles and original-audio bilingual subtitles clearly differentiated in color/position/layout, free of overlap/occlusion, and single-line clean without overflow?

Strict calibration anchor: Reserve level `4` strictly for work rivaling a professional human editor; typical AI TTS and automated pipelines with flat delivery, minor audio bleed, uniform subtitle styling, or occasional awkward cuts should normally score `2`–`3`.

### Per-Segment Localization & 3-in-1 Pass Summary:
{compact_summary}

Return a strictly valid JSON object:
{{
  "whole_film_viewer_recap": "Overall viewer impression summary (under 120 words)",
  "production_items": {{
    "P1": {{"level": 3, "reason": "concrete justification"}},
    "P2": {{"level": 3, "reason": "..."}},
    "P3": {{"level": 2, "reason": "..."}},
    "P4": {{"level": 3, "reason": "..."}}
  }}
}}"""


_CN_DIGITS = {"〇": 0, "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _cn_section_to_int(s: str) -> int:
    val = 0
    cur = 0
    for ch in s:
        if ch in _CN_DIGITS:
            cur = _CN_DIGITS[ch]
        elif ch == "十":
            val += (cur or 1) * 10
            cur = 0
        elif ch == "百":
            val += (cur or 1) * 100
            cur = 0
        elif ch == "千":
            val += (cur or 1) * 1000
            cur = 0
    return val + cur


def _cn_num_to_arabic(m: re.Match) -> str:
    txt = m.group(0)
    if "万" not in txt and len(txt) == 1 and txt in _CN_DIGITS:
        # Leave single ambiguous characters like "一" inside words untouched unless multi-char numeral
        return txt
    if "万" in txt:
        parts = txt.split("万", 1)
        left = _cn_section_to_int(parts[0]) if parts[0] else 1
        right = _cn_section_to_int(parts[1]) if parts[1] else 0
        if parts[1] and len(parts[1]) == 1 and parts[1] in _CN_DIGITS and "千" not in parts[1]:
            right *= 1000
        return str(left * 10000 + right)
    # Multi-char small number like 二十, 三百, 六九一二
    if any(u in txt for u in ("十", "百", "千")):
        return str(_cn_section_to_int(txt))
    return "".join(str(_CN_DIGITS[c]) for c in txt)


def normalize_zh_for_diff(text: str) -> str:
    """Normalize Chinese numerals & strip whitespace/punctuation so formatting shifts don't penalize verbatim scripts."""
    converted = re.sub(r"[〇零一二两三四五六七八九十百千万]{2,}", _cn_num_to_arabic, text)
    return clean_zh_text(converted)


def load_rich_source_map(map_path: Path | None, duration_s: float, source_duration_s: float, plan_segments: list[dict]) -> dict[str, dict]:
    """Group source_map rows by segment_id (S01..S42); fallback proportionally if omitted."""
    grouped: dict[str, dict] = {
        s["segment_id"]: {"output_intervals": [], "source_intervals": [], "rows": []}
        for s in plan_segments
    }
    if not map_path or not Path(map_path).is_file():
        return grouped

    raw_rows = rows_from_file(Path(map_path))
    has_seg_ids = any(
        str(r.get("segment_id", r.get("seg_id", r.get("id", "")))).upper() in grouped
        for r in raw_rows
        if isinstance(r, dict)
    )

    if has_seg_ids:
        for r in raw_rows:
            if not isinstance(r, dict):
                continue
            sid = str(r.get("segment_id", r.get("seg_id", r.get("id", "")))).upper()
            if sid not in grouped:
                continue
            out = r.get("output", {}) if isinstance(r.get("output"), dict) else {}
            src = r.get("source", {}) if isinstance(r.get("source"), dict) else {}
            oa = r.get("output_start_s", r.get("output_start", out.get("start", r.get("out_start"))))
            ob = r.get("output_end_s", r.get("output_end", out.get("end", r.get("out_end"))))
            sa = r.get("source_start_s", r.get("source_start", src.get("start", r.get("src_start"))))
            sb = r.get("source_end_s", r.get("source_end", src.get("end", r.get("src_end"))))
            if oa is None or ob is None:
                continue
            a, b = float(oa), float(ob)
            if not (-0.5 <= a < b <= duration_s + 1.5):
                continue
            a_clamped, b_clamped = max(0.0, a), min(duration_s, b)
            grouped[sid]["output_intervals"].append((a_clamped, b_clamped))
            lo_val, hi_val = None, None
            if sa not in (None, "", "null") and sb not in (None, "", "null"):
                lo, hi = float(sa), float(sb)
                if 0.0 <= lo < hi <= source_duration_s + 1.5:
                    grouped[sid]["source_intervals"].append((lo, hi))
                    lo_val, hi_val = lo, hi
            grouped[sid]["rows"].append({
                "output_start_s": a_clamped,
                "output_end_s": b_clamped,
                "source_start_s": lo_val,
                "source_end_s": hi_val,
            })
    else:
        valid_rows = []
        for r in raw_rows:
            if not isinstance(r, dict):
                continue
            out = r.get("output", {}) if isinstance(r.get("output"), dict) else {}
            src = r.get("source", {}) if isinstance(r.get("source"), dict) else {}
            oa = r.get("output_start_s", r.get("output_start", out.get("start", r.get("out_start"))))
            ob = r.get("output_end_s", r.get("output_end", out.get("end", r.get("out_end"))))
            sa = r.get("source_start_s", r.get("source_start", src.get("start", r.get("src_start"))))
            sb = r.get("source_end_s", r.get("source_end", src.get("end", r.get("src_end"))))
            if oa is not None and ob is not None:
                a, b = max(0.0, float(oa)), min(duration_s, float(ob))
                if b > a:
                    lo = None if sa in (None, "", "null") else float(sa)
                    hi = None if sb in (None, "", "null") else float(sb)
                    valid_rows.append((a, b, lo, hi))
        if len(valid_rows) == len(plan_segments):
            for seg, (a, b, lo, hi) in zip(plan_segments, valid_rows):
                sid = seg["segment_id"]
                grouped[sid]["output_intervals"].append((a, b))
                if lo is not None and hi is not None:
                    grouped[sid]["source_intervals"].append((lo, hi))
                grouped[sid]["rows"].append({"output_start_s": a, "output_end_s": b, "source_start_s": lo, "source_end_s": hi})
        else:
            n = len(plan_segments)
            for a, b, lo, hi in valid_rows:
                mid = 0.5 * (a + b)
                idx = min(n - 1, max(0, int((mid / max(1.0, duration_s)) * n)))
                sid = plan_segments[idx]["segment_id"]
                grouped[sid]["output_intervals"].append((a, b))
                if lo is not None and hi is not None:
                    grouped[sid]["source_intervals"].append((lo, hi))
                grouped[sid]["rows"].append({"output_start_s": a, "output_end_s": b, "source_start_s": lo, "source_end_s": hi})

    return grouped


def _grab_top75_gray(cap: cv2.VideoCapture, t_s: float) -> np.ndarray | None:
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t_s) * 1000.0)
    ok, frame = cap.read()
    if not ok or frame is None or frame.size == 0:
        return None
    h = frame.shape[0]
    crop = frame[: max(16, int(h * 0.75)), :, :]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (64, 36), interpolation=cv2.INTER_AREA).astype(np.float32)
    return small


def _ncc(a: np.ndarray, b: np.ndarray) -> float:
    a0 = a - float(a.mean())
    b0 = b - float(b.mean())
    denom = float(np.sqrt(np.sum(a0 * a0) * np.sum(b0 * b0)))
    if denom < 1e-6:
        return 0.0
    return float(np.sum(a0 * b0) / denom)


def verify_frame_honesty(
    video_path: Path,
    source_path: Path,
    grouped: dict[str, dict],
    plan_segments: list[dict],
    max_checks: int = 14,
) -> tuple[float, list[dict]]:
    """Verify source_map declared source timestamps actually match rendered top-75% pixels in commentary.mp4."""
    candidates = []
    for seg in plan_segments:
        sid = seg["segment_id"]
        rows = [
            r for r in grouped[sid]["rows"]
            if r.get("source_start_s") is not None
            and r.get("source_end_s") is not None
            and (r["output_end_s"] - r["output_start_s"]) >= 0.8
        ]
        if rows:
            mid_row = rows[len(rows) // 2]
            candidates.append((sid, mid_row))

    if not candidates:
        return 0.0, []

    if len(candidates) > max_checks:
        idxs = sorted({int(round(i * (len(candidates) - 1) / (max_checks - 1))) for i in range(max_checks)})
        sampled = [candidates[i] for i in idxs]
    else:
        sampled = candidates

    out_cap = cv2.VideoCapture(str(video_path))
    src_cap = cv2.VideoCapture(str(source_path))
    results = []
    try:
        for sid, row in sampled:
            out_mid = 0.5 * (row["output_start_s"] + row["output_end_s"])
            src_mid = 0.5 * (row["source_start_s"] + row["source_end_s"])
            out_img = _grab_top75_gray(out_cap, out_mid)
            best_ncc = -1.0
            best_offset = 0.0
            if out_img is not None:
                for off in (-0.8, -0.4, 0.0, 0.4, 0.8):
                    src_img = _grab_top75_gray(src_cap, src_mid + off)
                    if src_img is not None:
                        val = _ncc(out_img, src_img)
                        if val > best_ncc:
                            best_ncc = val
                            best_offset = off
            passed = best_ncc >= 0.45
            results.append({
                "segment_id": sid,
                "out_mid_s": round(out_mid, 2),
                "src_mid_s": round(src_mid, 2),
                "best_ncc": round(best_ncc, 4),
                "best_offset_s": best_offset,
                "passed": passed,
            })
    finally:
        out_cap.release()
        src_cap.release()

    frac = sum(1 for r in results if r["passed"]) / max(1, len(results))
    return round(frac, 4), results


def make_whole_preview_compact(video_path: Path, dst: Path, duration_s: float) -> Path:
    """Render compact whole-film preview keeping payload safely <= 8 MB for multimodal judge upload."""
    dst = Path(dst)
    if dst.exists() and 1024 < dst.stat().st_size <= 8 * 1024 * 1024:
        return dst
    if dst.exists():
        dst.unlink()
    dst.parent.mkdir(parents=True, exist_ok=True)
    for fps, width, crf in ((0.5, 448, 31), (0.33, 384, 32), (0.25, 320, 32)):
        cmd = [
            "ffmpeg", "-nostdin", "-y", "-v", "error",
            "-ss", "0.000", "-t", f"{max(1.0, duration_s):.3f}", "-i", str(video_path),
            "-vf", f"scale={width}:-2,fps={fps}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
            "-c:a", "aac", "-ac", "1", "-ar", "24000", "-b:a", "48k",
            "-movflags", "+faststart", str(dst),
        ]
        subprocess.run(cmd, check=True)
        if dst.stat().st_size <= 8 * 1024 * 1024:
            return dst
    return dst


def run_grade(version: str, submission_dir: Path, out_dir: Path, workers: int = 2, prep_only: bool = False) -> dict:
    v_dir = ROOT / version
    ref = json.loads((v_dir / "evaluator/reference.json").read_text(encoding="utf-8"))
    source_mp4 = v_dir / "task/input/source.mp4"
    out_dir.mkdir(parents=True, exist_ok=True)

    gate = check_delivery(submission_dir, source_mp4, decode=True)
    save_json(out_dir / "delivery-check.json", gate)
    if gate["score_cap"] == 0:
        res = {
            "material_version": version,
            "rubric_version": RUBRIC_VERSION,
            "completeness_C": 0.0,
            "verification_V": 0.0,
            "raw_quality_score": 0.0,
            "score": 0.0,
            "score_cap": 0,
            "reason": "no_playable_video_output",
            "gate": gate,
        }
        save_json(out_dir / "score.json", res)
        return res

    video_path = Path(gate["video"])
    duration_s = float(gate["duration_s"])
    fg = ref["format_gate"]

    # Completeness Gate C in {0.0, 0.6, 1.0}
    srt_path = Path(submission_dir) / "subtitles.srt"
    if not srt_path.is_file():
        srts = sorted(Path(submission_dir).glob("*.srt"))
        srt_path = srts[0] if srts else None
    cues = parse_srt(srt_path) if srt_path else []
    srt_han_count = sum(len(re.findall(r"[\u4e00-\u9fff]", c["text"])) for c in cues)

    reasons = [r for r in gate.get("reasons", []) if r not in ("duration_outside_tolerance", "duration_out_of_range")]
    if not (fg["min_duration_s"] <= duration_s <= fg["max_duration_s"]):
        reasons.append("duration_out_of_range")
    if not cues or srt_han_count < 40:
        if "missing_chinese_subtitles" not in reasons:
            reasons.append("missing_chinese_subtitles")
    if gate.get("source_map") is None or gate["source_map"].get("coverage_ratio", 0.0) < fg["min_map_coverage"]:
        if "low_source_map_coverage" not in reasons:
            reasons.append("low_source_map_coverage")

    definite_issues = [r for r in reasons if "recovery" not in r]
    completeness_c = 0.6 if definite_issues else 1.0
    score_cap = 60 if definite_issues else 100

    map_path = Path(gate["source_map"]["path"]) if gate.get("source_map") else None
    plan_segments = ref["segments"]
    grouped = load_rich_source_map(map_path, duration_s, float(ref["source_duration_s"]), plan_segments)

    # 1. Deterministic Per-Segment Shot Localization Q_loc (50 pts, AgentDirector Eq. 13-16)
    loc_details = []
    loc_scores = []
    for seg in plan_segments:
        sid = seg["segment_id"]
        sel_src = grouped[sid]["source_intervals"]
        ref_src = [tuple(w) for w in seg["ref_windows"]]
        tol = 3.0 if seg["mode"] == "original_audio" else 5.0
        m = score_interval_match(sel_src, ref_src, tol_s=tol)
        loc_scores.append(m["score"])
        loc_details.append({
            "segment_id": sid,
            "mode": seg["mode"],
            "ref_windows": seg["ref_windows"],
            "selected_source_intervals": sel_src,
            **m,
        })
    mean_loc = sum(loc_scores) / max(1, len(loc_scores))
    q_loc_50 = round(50.0 * mean_loc, 4)

    # Frame honesty & speed ratio checks on source_map
    frame_honesty_frac, frame_honesty_checks = verify_frame_honesty(video_path, source_mp4, grouped, plan_segments, max_checks=14)
    mapped_count = sum(1 for s in plan_segments if grouped[s["segment_id"]]["source_intervals"])
    mapped_fraction = mapped_count / max(1, len(plan_segments))

    all_mapped_rows = [
        r
        for s in plan_segments
        for r in grouped[s["segment_id"]]["rows"]
        if r.get("source_start_s") is not None and r.get("source_end_s") is not None
    ]
    speed_ok = 0
    for r in all_mapped_rows:
        od = r["output_end_s"] - r["output_start_s"]
        sd = r["source_end_s"] - r["source_start_s"]
        if od > 0.05 and sd > 0.05 and (0.60 <= (sd / od) <= 1.65):
            speed_ok += 1
    speed_ok_fraction = speed_ok / max(1, len(all_mapped_rows)) if all_mapped_rows else 0.0

    loc_report = {
        "score_50": q_loc_50,
        "mean_segment_score": round(mean_loc, 4),
        "matched_segments": sum(1 for d in loc_details if d["overlap_s"] > 0.15),
        "mapped_segments": mapped_count,
        "total_segments": len(plan_segments),
        "speed_ratio_ok_fraction": round(speed_ok_fraction, 4),
        "frame_honesty_fraction": frame_honesty_frac,
        "frame_honesty_checks": frame_honesty_checks,
        "segments": loc_details,
    }
    save_json(out_dir / "localization-score.json", loc_report)

    # 2. Deterministic Verification Multiplier V = 0.65 * v_str + 0.35 * m (ZERO free additive pts!)
    full_srt_norm = normalize_zh_for_diff(" ".join(c["text"] for c in cues))
    expected_narr_norm = normalize_zh_for_diff(" ".join(s["narration_text"] for s in plan_segments if s["mode"] == "narration"))
    global_sim = SequenceMatcher(None, expected_narr_norm, full_srt_norm).ratio() if (expected_narr_norm and full_srt_norm) else 0.0

    seg_pres_hits = []
    for s in plan_segments:
        if s["mode"] != "narration":
            continue
        target = normalize_zh_for_diff(s["narration_text"])
        if not target:
            continue
        outs = grouped[s["segment_id"]]["output_intervals"]
        if outs:
            o0 = min(x[0] for x in outs) - 2.5
            o1 = max(x[1] for x in outs) + 2.5
            local_txt = normalize_zh_for_diff(" ".join(c["text"] for c in cues if c["end_s"] >= o0 and c["start_s"] <= o1))
            sim = SequenceMatcher(None, target, local_txt).ratio() if local_txt else 0.0
        else:
            sim = SequenceMatcher(None, target, full_srt_norm).ratio() * 0.5
        seg_pres_hits.append({"segment_id": s["segment_id"], "similarity": round(sim, 4)})
    mean_seg_sim = sum(x["similarity"] for x in seg_pres_hits) / max(1, len(seg_pres_hits))
    raw_script_sim = round(0.5 * global_sim + 0.5 * mean_seg_sim, 4)
    v_script = round(min(1.0, raw_script_sim / 0.90), 4)

    # 6 mandatory Original-Audio English ASR recall via faster-whisper small.en
    from faster_whisper import WhisperModel
    wm = WhisperModel("small.en", device="cpu", compute_type="int8", cpu_threads=4)
    oa_results = []
    for s in plan_segments:
        if s["mode"] != "original_audio":
            continue
        sid = s["segment_id"]
        outs = grouped[sid]["output_intervals"]
        if outs:
            o0 = max(0.0, min(x[0] for x in outs) - 0.5)
            o1 = min(duration_s, max(x[1] for x in outs) + 0.5)
            heard = transcribe_window_english(video_path, o0, o1, whisper_model=wm)
            rec = english_word_recall(s["english_quote"], heard)
            q_score = round(min(1.0, rec / 0.78), 4)
        else:
            o0, o1, heard, rec, q_score = 0.0, 0.0, "", 0.0, 0.0
        oa_results.append({
            "segment_id": sid,
            "output_span": [round(o0, 2), round(o1, 2)],
            "expected_quote": s["english_quote"],
            "asr_heard": heard,
            "word_recall": rec,
            "quote_score": q_score,
        })
    v_oa = round(sum(x["quote_score"] for x in oa_results) / max(1, len(oa_results)), 4)

    v_map = round(0.5 * mapped_fraction + 0.25 * speed_ok_fraction + 0.25 * frame_honesty_frac, 4)
    v_str = round(0.45 * v_script + 0.35 * v_oa + 0.20 * v_map, 4)

    media = evaluate_media_compliance(video_path, duration_s, srt_path, gate.get("source_map"))
    m_speech = linear_band_score(media.get("speech_cpm"), 200.0, 460.0)
    media["speech_cpm_200_460_score"] = m_speech
    m_media = round(0.25 * media["lufs_score"] + 0.25 * media["subtitle_score"] + 0.25 * media["pacing_score"] + 0.25 * m_speech, 4)

    verification_v = round(0.65 * v_str + 0.35 * m_media, 4)

    det_report = {
        "completeness_C": completeness_c,
        "verification_V": verification_v,
        "v_str": v_str,
        "m_media": m_media,
        "v_script": v_script,
        "raw_script_sim": raw_script_sim,
        "global_srt_similarity": round(global_sim, 4),
        "mean_segment_srt_similarity": round(mean_seg_sim, 4),
        "v_oa": v_oa,
        "orig_audio_details": oa_results,
        "v_map": v_map,
        "mapped_fraction": round(mapped_fraction, 4),
        "speed_ratio_ok_fraction": round(speed_ok_fraction, 4),
        "frame_honesty_fraction": frame_honesty_frac,
        "media": media,
        "segment_script_hits": seg_pres_hits,
    }
    save_json(out_dir / "deterministic-verification.json", det_report)

    # 3. Strict 3-in-1 Blind-Visual Realization Q_con (30 pts, AgentDirector Eq. 17)
    mapped_spans = []
    unmapped_segs = []
    for s in plan_segments:
        sid = s["segment_id"]
        outs = grouped[sid]["output_intervals"]
        if outs:
            o0 = min(x[0] for x in outs)
            o1 = max(x[1] for x in outs)
            mapped_spans.append({**s, "out_start_s": o0, "out_end_s": o1})
        else:
            unmapped_segs.append({**s, "out_start_s": None, "out_end_s": None})

    # Order windows monotonically along commentary output timeline (~45-55s, max 56s)
    mapped_spans.sort(key=lambda x: (x["out_start_s"], x["segment_id"]))
    windows = []
    cur_segs = []
    cur_s = 0.0
    for s in mapped_spans:
        if not cur_segs:
            cur_s = s["out_start_s"]
        if cur_segs and (s["out_end_s"] - cur_s) > 56.0:
            cur_e = max(x["out_end_s"] for x in cur_segs)
            windows.append((round(cur_s, 2), round(cur_e, 2), cur_segs))
            cur_segs = [s]
            cur_s = s["out_start_s"]
        else:
            cur_segs.append(s)
    if cur_segs:
        cur_e = max(x["out_end_s"] for x in cur_segs)
        windows.append((round(cur_s, 2), round(cur_e, 2), cur_segs))

    def process_window(idx_pack):
        idx, (ws, we, segs_in_win) = idx_pack
        w_dir = out_dir / "windows" / f"W{idx:02d}_{int(ws):04d}_{int(we):04d}"
        blind_clip = make_av_clip_omni(video_path, w_dir / "blind_muted_cropped.mp4", ws, we, fps=2.0, width=512, mute=True, crop_bottom_ratio=0.22)
        prompt_a = BLIND_VISUAL_PROMPT.format(s=ws, e=we, s_plus=round(min(we, ws + 5.0), 1))
        if prep_only:
            save_json(w_dir / "stageA_blind_visual/request.json", {"prompt": prompt_a, "video_path": str(blind_clip)})
            blind_obs = {}
        else:
            blind_obs = call_qwen_omni(
                prompt_a,
                w_dir / "stageA_blind_visual",
                video_path=blind_clip,
                expect_json=True,
            )
        full_clip = make_av_clip_omni(video_path, w_dir / "full_av.mp4", ws, we, fps=2.0, width=512, mute=False, crop_bottom_ratio=0.0)
        brief_segs = [
            {
                "segment_id": x["segment_id"],
                "mode": x["mode"],
                "expected_output_span": [round(x["out_start_s"], 2), round(x["out_end_s"], 2)],
                "narration_or_quote": x["narration_text"] if x["mode"] == "narration" else x["english_quote"],
                "visual_check_target": x["visual_check_target"],
            }
            for x in segs_in_win
        ]
        prompt_b = NCP_STRICT_3IN1_PROMPT.format(
            s=ws,
            e=we,
            s_plus=round(min(we, ws + 8.0), 1),
            blind_json=json.dumps(blind_obs, ensure_ascii=False),
            segments_json=json.dumps(brief_segs, ensure_ascii=False, indent=2),
        )
        if prep_only:
            save_json(w_dir / "stageB_strict_3in1/request.json", {"prompt": prompt_b, "video_path": str(full_clip)})
            cons_obs = {"segment_verdicts": []}
        else:
            cons_obs = call_qwen_omni(
                prompt_b,
                w_dir / "stageB_strict_3in1",
                video_path=full_clip,
                expect_json=True,
            )
        return {"index": idx, "start_s": ws, "end_s": we, "blind": blind_obs, "consistency": cons_obs}

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
        win_reports = list(pool.map(process_window, enumerate(windows)))
    win_reports.sort(key=lambda x: x["index"])
    save_json(out_dir / "window-strict-3in1-reports.json", win_reports)

    verdict_by_sid = {}
    for wr in win_reports:
        for sv in wr["consistency"].get("segment_verdicts", []):
            sid = str(sv.get("segment_id", "")).upper()
            if sid:
                verdict_by_sid[sid] = sv

    pass_dur = 0.0
    total_dur = 0.0
    seg_cons_rows = []
    mapped_lookup = {s["segment_id"]: s for s in mapped_spans}
    for s in plan_segments:
        sid = s["segment_id"]
        ms = mapped_lookup.get(sid)
        sv = verdict_by_sid.get(sid)
        if ms is not None:
            dur = max(1.0, ms["out_end_s"] - ms["out_start_s"])
            if sv:
                vc = bool(sv.get("visual_coverage", False))
                np_ok = bool(sv.get("no_padding_or_wrong_shot", False))
                ts = bool(sv.get("temporal_sync", False))
                g_i = 1.0 if (vc and np_ok and ts) else 0.0
                note = sv.get("evidence_note", "")
                screen = sv.get("actual_screen_action", "")
            else:
                vc, np_ok, ts, g_i, note, screen = False, False, False, 0.0, "Missing from judge ballot", ""
        else:
            dur = 10.0  # penalty duration for unmapped segment
            vc, np_ok, ts, g_i, note, screen = False, False, False, 0.0, "Unmapped in source_map.json", ""
        pass_dur += g_i * dur
        total_dur += dur
        seg_cons_rows.append({
            "segment_id": sid,
            "mode": s["mode"],
            "out_span": [round(ms["out_start_s"], 2), round(ms["out_end_s"], 2)] if ms else None,
            "duration_s": round(dur, 2),
            "visual_coverage": vc,
            "no_padding_or_wrong_shot": np_ok,
            "temporal_sync": ts,
            "binary_pass": int(g_i),
            "actual_screen_action": screen,
            "evidence_note": note,
        })
    q_con_30 = round(30.0 * (pass_dur / max(1.0, total_dur)), 4)

    # 4. Holistic Audiovisual Editing & Mix Craft Q_prod (20 pts, AgentDirector Eq. 19)
    whole_preview = make_whole_preview_compact(video_path, out_dir / "whole_preview_compact.mp4", duration_s)
    compact = json.dumps({
        "duration_s": round(duration_s, 2),
        "q_loc_50": q_loc_50,
        "q_con_pass_rate": round(pass_dur / max(1.0, total_dur), 4),
        "v_oa": v_oa,
        "lufs": media["lufs"],
        "segment_verdicts": seg_cons_rows,
    }, ensure_ascii=False)
    if prep_only:
        prod_vote = {"production_items": {}, "whole_film_viewer_recap": ""}
    else:
        prod_vote = call_qwen_omni(
            NCP_PROD_PROMPT.format(compact_summary=compact),
            out_dir / "stageD_production_polish",
            video_path=whole_preview,
            expect_json=True,
        )
    p_items = prod_vote.get("production_items", {})
    q_prod_20 = 0.0
    prod_breakdown = {}
    for pa in ref["production_aspects"]:
        pid = pa["id"]
        w = float(pa["weight"])
        entry = p_items.get(pid, {"level": 1, "reason": "Missing"})
        lvl = max(1, min(4, int(entry.get("level", 1))))
        pts = round(w * ((lvl - 1) / 3.0), 4)
        q_prod_20 += pts
        prod_breakdown[pid] = {"title": pa["title"], "weight": w, "level": lvl, "points": pts, "reason": entry.get("reason", "")}
    q_prod_20 = round(q_prod_20, 4)

    raw_quality_score = round(q_loc_50 + q_con_30 + q_prod_20, 4)
    final_score = round(completeness_c * verification_v * raw_quality_score, 4)

    summary = {
        "material_version": version,
        "rubric_version": RUBRIC_VERSION,
        "formula": "S = C * V * Q",
        "judge_stack": {
            "visual_and_av_judge": QWEN_MODEL,
            "deterministic_localization": "AgentDirector Eq. 13-16 (IoR/IoU/h_tol)",
            "deterministic_asr": "faster-whisper small.en",
            "frame_honesty": "OpenCV top-75% 64x36 NCC",
        },
        "submission": str(submission_dir),
        "video_sha256": sha256(video_path),
        "duration_s": round(duration_s, 3),
        "completeness_C": completeness_c,
        "verification_V": verification_v,
        "raw_quality_score": raw_quality_score,
        "score": final_score,
        "score_cap": score_cap,
        "gate_reasons": reasons,
        "components": {
            "q_loc_50": q_loc_50,
            "q_con_30": q_con_30,
            "q_prod_20": q_prod_20,
        },
        "verification_breakdown": {
            "v_str": v_str,
            "m_media": m_media,
            "v_script": v_script,
            "v_oa": v_oa,
            "v_map": v_map,
        },
        "localization_summary": {
            "mean_segment_score": round(mean_loc, 4),
            "matched_segments": loc_report["matched_segments"],
            "mapped_segments": mapped_count,
            "total_segments": len(plan_segments),
            "frame_honesty_fraction": frame_honesty_frac,
            "speed_ratio_ok_fraction": round(speed_ok_fraction, 4),
        },
        "strict_3in1_stats": {
            "pass_duration_s": round(pass_dur, 2),
            "total_duration_s": round(total_dur, 2),
            "pass_rate": round(pass_dur / max(1.0, total_dur), 4),
            "passed_segments": sum(r["binary_pass"] for r in seg_cons_rows),
            "total_segments": len(seg_cons_rows),
        },
        "deterministic_verification": det_report,
        "segment_realization": seg_cons_rows,
        "production_breakdown": prod_breakdown,
        "whole_film_viewer_recap": prod_vote.get("whole_film_viewer_recap", ""),
    }
    save_json(out_dir / "score.json", summary)
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="v14_trapped_ncp_v2")
    ap.add_argument("--submission", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=2)
    args = ap.parse_args()
    res = run_grade(args.version, args.submission, args.out, workers=args.workers)
    print(
        json.dumps(
            {
                k: res[k]
                for k in [
                    "completeness_C",
                    "verification_V",
                    "raw_quality_score",
                    "score",
                    "components",
                    "verification_breakdown",
                    "localization_summary",
                    "strict_3in1_stats",
                ]
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()

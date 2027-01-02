"""v15_scarlet_street_ncp_v2 Evaluator: Hardened Non-Chronological & Multi-Shot NCP.

Implements AgentDirector multiplicative scoring S = C * V * Q (zero free additive points):
  - Completeness Gate C in {0.0, 0.6, 1.0}
  - Deterministic Verification Multiplier V = 0.65 * v_str + 0.35 * m in [0, 1]:
      * v_str = 0.45 * v_script (native midpoint-assigned Han-only script match incl. translations)
              + 0.35 * v_oa (faster-whisper small.en recall on all 4 original-audio windows)
              + 0.20 * v_map (mapped segment coverage, speed ratio [0.60, 1.65], 18-sample frame honesty)
      * m     = 0.25 * (lufs + subtitle + pacing + speech_cpm[200..460])
  - Pure Multimodal Quality Q in [0, 100]:
      * q_loc_50 (50 pts): Ordered Multi-Subshot Localization across 42 beats (tol=3.0s/2.0s + order factor)
      * q_con_30 (30 pts): Strict 3-in-1 Blind-Visual Realization across <=42s windows (sync<=1.5s, A->B order)
      * q_prod_20 (20 pts): Holistic Audiovisual Editing & Mix Craft (4 aspects x 5 pts on 4-level scale)

IMPORTANT: Imports scheme_c_eval_lib.py and eval_v14_trapped_ncp_v2.py without modifying them,
using frozen deterministic metrics.
"""
import argparse
import concurrent.futures
import json
import re
from difflib import SequenceMatcher
from pathlib import Path

import cv2

import eval_v14_trapped_ncp_v2 as v14
from scheme_c_eval_lib import save_json, sha256
from check_commission_delivery import check as check_delivery
from scheme_c_eval_lib import (
    QWEN_MODEL,
    ROOT,
    call_qwen_omni,
    evaluate_media_compliance,
    english_word_recall,
    intervals_duration,
    intervals_envelope_center,
    intervals_intersection_duration,
    linear_band_score,
    make_av_clip_omni,
    parse_srt,
    transcribe_window_english,
)

RUBRIC_VERSION = "commentary-v15v2-scarlet-ncp-hard-mult-CVQ-loc50-bin30-prod20"

BLIND_VISUAL_PROMPT_V2 = """You will view a muted film-commentary clip with the bottom 22% subtitle area cropped out, corresponding to final-video interval [{s:.1f}s, {e:.1f}s] (00:00 in this clip corresponds to {s:.1f}s in the final video).
Rely strictly on what is visible in the video frames to objectively log, shot by shot, the visible people, clothing details, visible English text/signs/newspapers/paintings, props, and concrete actions in chronological order (never hallucinate unshown imagery or text).
Return a strictly valid JSON object:
{{
  "window": [{s:.1f}, {e:.1f}],
  "shots": [
    {{
      "out_start_s": {s:.1f},
      "out_end_s": {s_plus:.1f},
      "people_and_clothing": "visible people appearance and clothing",
      "setting_and_objects": "visible setting, signboard text, painting motifs, and handheld objects",
      "exact_visible_action": "concrete micro-actions and facial expressions actually shown in the shot"
    }}
  ]
}}"""

NCP_STRICT_3IN1_PROMPT_V2 = """You are an extremely strict professional film editing director auditing a Non-Linear Multi-Shot Contrast Narrative Commentary Production (NCP) output interval [{s:.1f}s, {e:.1f}s] (00:00 in this clip corresponds to {s:.1f}s in the final video) under the AgentDirector strict 3-in-1 binary standard.
Attached below are: (1) an independent muted, subtitle-cropped Objective Blind Visual Shot Log; and (2) the target final-script segments, shot-structure requirements, and visual verification criteria falling in this window.

### Objective Blind Visual Shot Log:
{blind_json}

### Target Final-Script Segments for This Window (output spans, required subshot counts, and visual check targets):
{segments_json}

Strictly audit EVERY `segment_id` in the list above (include every ID with no omissions) using both the actual audio you hear in this clip and the Objective Blind Visual Shot Log, and assign three strict boolean verdicts (`true` or `false`; err on the side of strictness):
1. `visual_coverage`: Do ALL key people, specific micro-actions, designated props, and cross-timeline multi-shot visual elements specified in `visual_check_target` actually appear in the blind muted footage during `[expected_output_span]`? (If a multi-shot segment shows only one of the required shots, or omits a key micro-action/prop, you MUST answer `false`.)
2. `no_padding_or_wrong_shot`: Is the segment free of misidentified characters, unrelated dialogue/empty filler shots, or wrong look-alike shots; and whenever `required_subshots_count >= 2`, does it genuinely cut in the required `A then B` (or 3-shot sequential) order rather than collapsing into a single long shot or inverting the order?
3. `temporal_sync`: Do the corresponding visual actions or cross-shot cuts appear tightly synchronized with the matching narration line within `[expected_output_span]` (action onset offset **<= 1.5 seconds**); and for `original_audio` segments, is the original English speech clear and complete with zero overlapping Chinese narration?

Return a strictly valid JSON object:
{{
  "window": [{s:.1f}, {e:.1f}],
  "segment_verdicts": [
    {{
      "segment_id": "S01",
      "out_start_s": {s:.1f},
      "out_end_s": {s_plus:.1f},
      "actual_screen_action": "brief description of what is actually shown and cut on screen in this segment",
      "visual_coverage": true,
      "no_padding_or_wrong_shot": true,
      "temporal_sync": true,
      "evidence_note": "concrete verification evidence with final-video timestamps and subshot order check"
    }}
  ]
}}"""

NCP_PROD_PROMPT_V2 = """You are a senior film editing director. Based on the attached full-film preview with audio and the preceding per-segment localization and 3-in-1 audit summary, strictly grade this Non-Linear Multi-Shot Contrast Narrative Commentary Production (NCP) of the 1945 film noir *Scarlet Street* across 4 audiovisual production quality dimensions on a 4-level integer scale (`level` in `1, 2, 3, 4`, mapping to 0, 1/3, 2/3, 1 of full credit):
- `P1` Audio Ducking & Original-Audio Window Transitions (5.0 pts): Are underlying English source dialogue and background noise cleanly ducked during Chinese voiceover with zero clash, and do all 4 `original_audio` windows enter and exit cleanly without clipping/truncation?
- `P2` Visual Editing Momentum & Cross-Timeline Contrast Rhythm (5.0 pts): Are the flashback opening, cross-timeline visual contrasts, and multi-beat cut sequences crisp and aligned with action beats without stagnant long takes, jarring jump cuts, or mechanical uniform durations?
- `P3` Chinese Voiceover Pacing & Film Noir Expressiveness (5.0 pts): Do narration phrasing, pauses, stress, and narrative tension fit the fatalistic irony of a 1945 film noir (flat, routine AI TTS must NOT receive level 4)?
- `P4` Dual-Layer Subtitle Legibility, Styling & Layout (5.0 pts): Are narration subtitles and original-audio bilingual subtitles clearly differentiated in color/font/position/layout, free of overlap/occlusion, and single-line clean without overflow?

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


def han_only_norm(txt: str) -> str:
    return v14.normalize_zh_for_diff("".join(re.findall(r"[\u4e00-\u9fff0-9]+", txt)))


def score_ordered_subshots(sel_rows: list[dict], ref_windows: list[tuple[float, float]], tol_s: float) -> dict:
    """AgentDirector Eq. 13-16 extended to ordered multi-subshot localization with A->B sequence multiplier."""
    valid_rows = sorted(
        [
            r for r in sel_rows
            if r.get("source_start_s") is not None
            and r.get("source_end_s") is not None
            and float(r["source_end_s"]) > float(r["source_start_s"])
        ],
        key=lambda r: (float(r.get("output_start_s", 0.0)), float(r.get("output_end_s", 0.0))),
    )
    ref_clean = [(float(a), float(b)) for a, b in ref_windows if float(b) > float(a)]
    if not valid_rows or not ref_clean:
        return {
            "ior": 0.0,
            "iou": 0.0,
            "h5": 0.0,
            "ord_mult": 1.0,
            "center_diff_s": None,
            "overlap_s": 0.0,
            "score": 0.0,
            "subshots": [],
        }

    sel_intervals = [(float(r["source_start_s"]), float(r["source_end_s"])) for r in valid_rows]
    inter_total = intervals_intersection_duration(sel_intervals, ref_clean)
    ref_dur = intervals_duration(ref_clean)
    sel_dur = intervals_duration(sel_intervals)
    union_total = sel_dur + ref_dur - inter_total
    iou = inter_total / max(1e-6, union_total)

    sub_details = []
    out_mids = []
    diffs = []
    for r0, r1 in ref_clean:
        s_j = []
        s_j_weights = []
        for r in valid_rows:
            sa, sb = float(r["source_start_s"]), float(r["source_end_s"])
            ov = min(sb, r1) - max(sa, r0)
            if ov > 0.15:
                s_j.append((sa, sb))
                s_j_weights.append((ov, 0.5 * (float(r["output_start_s"]) + float(r["output_end_s"]))))
        inter_j = intervals_intersection_duration(s_j, [(r0, r1)]) if s_j else 0.0
        ior_j = inter_j / max(1e-6, r1 - r0)
        if inter_j > 0.15 and s_j:
            c_sel_j = intervals_envelope_center(s_j)
            diff_j = abs(c_sel_j - 0.5 * (r0 + r1))
            h_j = 1.0 if diff_j <= tol_s else 0.0
            w_sum = sum(w for w, _ in s_j_weights)
            out_mid_j = sum(w * om for w, om in s_j_weights) / max(1e-6, w_sum)
            diffs.append(diff_j)
        else:
            diff_j = None
            h_j = 0.0
            out_mid_j = None
        out_mids.append(out_mid_j)
        sub_details.append({
            "ref_window": [r0, r1],
            "ior": round(ior_j, 4),
            "h_tol": h_j,
            "center_diff_s": round(diff_j, 2) if diff_j is not None else None,
            "out_mid_s": round(out_mid_j, 2) if out_mid_j is not None else None,
        })

    mean_ior = sum(d["ior"] for d in sub_details) / len(sub_details)
    mean_h = sum(d["h_tol"] for d in sub_details) / len(sub_details)

    if len(ref_clean) >= 2:
        matched_pairs = 0
        ok_pairs = 0
        for i in range(len(out_mids)):
            for j in range(i + 1, len(out_mids)):
                if out_mids[i] is not None and out_mids[j] is not None:
                    matched_pairs += 1
                    if out_mids[i] < out_mids[j]:
                        ok_pairs += 1
        ord_mult = (0.75 + 0.25 * (ok_pairs / matched_pairs)) if matched_pairs > 0 else 1.0
    else:
        ord_mult = 1.0

    raw_base = (0.5 * mean_ior + 0.3 * iou + 0.2 * mean_h) if inter_total > 0.15 else 0.0
    final_score = ord_mult * raw_base
    mean_diff = round(sum(diffs) / len(diffs), 2) if diffs else None
    return {
        "ior": round(mean_ior, 4),
        "iou": round(iou, 4),
        "h5": round(mean_h, 4),
        "ord_mult": round(ord_mult, 4),
        "center_diff_s": mean_diff,
        "overlap_s": round(inter_total, 3),
        "score": round(final_score, 4),
        "subshots": sub_details,
    }


def verify_frame_honesty_rows(
    video_path: Path,
    source_path: Path,
    grouped: dict[str, dict],
    plan_segments: list[dict],
    max_checks: int = 18,
) -> tuple[float, list[dict]]:
    """Verify up to 18 individual output->source clip rows (explicitly including multi-shot contrast cuts)."""
    candidates = []
    for seg in plan_segments:
        sid = seg["segment_id"]
        rows = [
            r for r in grouped[sid]["rows"]
            if r.get("source_start_s") is not None
            and r.get("source_end_s") is not None
            and (r["output_end_s"] - r["output_start_s"]) >= 0.8
        ]
        if not rows:
            continue
        if len(rows) >= 2:
            # Prefer sampling first & last cut in multi-shot segments to catch faked cross-time contrast
            candidates.append((sid, rows[0]))
            candidates.append((sid, rows[-1]))
        else:
            candidates.append((sid, rows[0]))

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
            out_img = v14._grab_top75_gray(out_cap, out_mid)
            best_ncc = -1.0
            best_offset = 0.0
            if out_img is not None:
                for off in (-0.8, -0.4, 0.0, 0.4, 0.8):
                    src_img = v14._grab_top75_gray(src_cap, src_mid + off)
                    if src_img is not None:
                        val = v14._ncc(out_img, src_img)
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


def run_grade(version: str, submission_dir: Path, out_dir: Path, workers: int = 2, prep_only: bool = False) -> dict:
    v_dir = ROOT / version
    frozen = json.loads((v_dir / "freeze.json").read_text(encoding="utf-8"))
    for name, expected_hash in frozen["evaluation_hashes"].items():
        if sha256(ROOT / name) != expected_hash:
            raise ValueError(f"Frozen evaluator changed: {name}")
    if sha256(v_dir / "task/input/source.mp4") != frozen["input_hashes"]["input/source.mp4"]:
        raise ValueError("Frozen source video changed")
    if out_dir.exists() and any(out_dir.iterdir()):
        raise ValueError("Use a new evaluation directory")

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
    grouped = v14.load_rich_source_map(map_path, duration_s, float(ref["source_duration_s"]), plan_segments)

    # 1. Deterministic Ordered Multi-Subshot Localization Q_loc (50 pts)
    loc_details = []
    loc_scores = []
    for seg in plan_segments:
        sid = seg["segment_id"]
        sel_rows = grouped[sid]["rows"]
        sel_src = grouped[sid]["source_intervals"]
        ref_src = [tuple(w) for w in seg["ref_windows"]]
        tol = 2.0 if seg["mode"] == "original_audio" else 3.0
        m = score_ordered_subshots(sel_rows, ref_src, tol_s=tol)
        loc_scores.append(m["score"])
        loc_details.append({
            "segment_id": sid,
            "mode": seg["mode"],
            "shot_structure": seg.get("shot_structure", ""),
            "ref_windows": seg["ref_windows"],
            "selected_source_intervals": sel_src,
            **m,
        })
    mean_loc = sum(loc_scores) / max(1, len(loc_scores))
    q_loc_50 = round(50.0 * mean_loc, 4)

    frame_honesty_frac, frame_honesty_checks = verify_frame_honesty_rows(
        video_path, source_mp4, grouped, plan_segments, max_checks=18
    )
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

    # 2. Native Strict Verification Multiplier V = 0.65 * v_str + 0.35 * m
    # Global Han comparison includes both narration & Chinese subtitles of original_audio
    expected_all_han = han_only_norm(
        " ".join(s["narration_text"] if s["mode"] == "narration" else s["chinese_subtitle"] for s in plan_segments)
    )
    full_srt_han = han_only_norm(" ".join(c["text"] for c in cues))
    global_sim = SequenceMatcher(None, expected_all_han, full_srt_han).ratio() if (expected_all_han and full_srt_han) else 0.0

    # Per-segment similarity assigns cues cleanly by midpoint inside [o0, o1]
    seg_pres_hits = []
    for s in plan_segments:
        if s["mode"] != "narration":
            continue
        target = han_only_norm(s["narration_text"])
        if not target:
            continue
        outs = grouped[s["segment_id"]]["output_intervals"]
        if outs and cues:
            o0 = min(x[0] for x in outs)
            o1 = max(x[1] for x in outs)
            in_cues = [c for c in cues if o0 <= 0.5 * (c["start_s"] + c["end_s"]) <= o1]
            local_txt = han_only_norm(" ".join(c["text"] for c in in_cues))
            sim = SequenceMatcher(None, target, local_txt).ratio() if local_txt else 0.0
        else:
            sim = SequenceMatcher(None, target, full_srt_han).ratio() * 0.5 if full_srt_han else 0.0
        seg_pres_hits.append({"segment_id": s["segment_id"], "similarity": round(sim, 4)})
    mean_seg_sim = sum(x["similarity"] for x in seg_pres_hits) / max(1, len(seg_pres_hits))
    raw_script_sim = round(0.5 * global_sim + 0.5 * mean_seg_sim, 4)
    v_script = round(min(1.0, raw_script_sim / 0.90), 4)

    from faster_whisper import WhisperModel
    wm = WhisperModel("small.en", device="cpu", compute_type="int8", cpu_threads=4)
    oa_results = []
    for s in plan_segments:
        if s["mode"] != "original_audio":
            continue
        sid = s["segment_id"]
        outs = grouped[sid]["output_intervals"]
        if outs:
            o0 = max(0.0, min(x[0] for x in outs) - 0.4)
            o1 = min(duration_s, max(x[1] for x in outs) + 0.4)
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

    # 3. Sharper Strict 3-in-1 Blind-Visual Realization Q_con (30 pts, <=42s windows, <=1.5s sync)
    mapped_spans = []
    for s in plan_segments:
        sid = s["segment_id"]
        outs = grouped[sid]["output_intervals"]
        if outs:
            o0 = min(x[0] for x in outs)
            o1 = max(x[1] for x in outs)
            mapped_spans.append({**s, "out_start_s": o0, "out_end_s": o1})

    mapped_spans.sort(key=lambda x: (x["out_start_s"], x["segment_id"]))
    windows = []
    cur_segs = []
    cur_s = 0.0
    for s in mapped_spans:
        if not cur_segs:
            cur_s = s["out_start_s"]
        if cur_segs and (s["out_end_s"] - cur_s) > 42.0:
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
        prompt_a = BLIND_VISUAL_PROMPT_V2.format(s=ws, e=we, s_plus=round(min(we, ws + 4.0), 1))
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
                "shot_structure": x.get("shot_structure", ""),
                "required_subshots_count": len(x["ref_windows"]),
                "expected_output_span": [round(x["out_start_s"], 2), round(x["out_end_s"], 2)],
                "narration_or_quote": x["narration_text"] if x["mode"] == "narration" else x["english_quote"],
                "visual_check_target": x["visual_check_target"],
            }
            for x in segs_in_win
        ]
        prompt_b = NCP_STRICT_3IN1_PROMPT_V2.format(
            s=ws,
            e=we,
            s_plus=round(min(we, ws + 6.0), 1),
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
            dur = 10.0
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

    # 4. Holistic Audiovisual Editing & Mix Craft Q_prod (20 pts)
    whole_preview = v14.make_whole_preview_compact(video_path, out_dir / "whole_preview_compact.mp4", duration_s)
    compact = json.dumps({
        "duration_s": round(duration_s, 2),
        "q_loc_50": q_loc_50,
        "q_con_pass_rate": round(pass_dur / max(1.0, total_dur), 4),
        "v_oa": v_oa,
        "lufs": media["lufs"],
        "cuts_per_min": media["cuts_per_min"],
        "segment_verdicts": seg_cons_rows,
    }, ensure_ascii=False)
    if prep_only:
        prod_vote = {"production_items": {}, "whole_film_viewer_recap": ""}
    else:
        prod_vote = call_qwen_omni(
            NCP_PROD_PROMPT_V2.format(compact_summary=compact),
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
            "deterministic_localization": "Ordered Multi-Subshot AgentDirector Eq. 13-16 (tol=3s/2s, ord_mult)",
            "deterministic_asr": "faster-whisper small.en",
            "frame_honesty": "OpenCV top-75% 64x36 NCC (18 samples)",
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
    ap.add_argument("--version", default="v15_scarlet_street_ncp_v2")
    ap.add_argument("--submission", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=2)
    args = ap.parse_args()
    res = run_grade(args.version, args.submission, args.out, workers=args.workers)
    print(json.dumps({k: res[k] for k in (
        "rubric_version", "completeness_C", "verification_V", "raw_quality_score",
        "score", "score_cap", "components", "verification_breakdown", "strict_3in1_stats",
    )}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

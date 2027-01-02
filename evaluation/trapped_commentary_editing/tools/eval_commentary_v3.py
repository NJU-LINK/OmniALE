"""Production rubric and localization data for the commentary evaluator."""
from __future__ import annotations

import json
from pathlib import Path

PROD_ITEMS_SPEC = [
    ("B01", "All original_audio windows throughout the film play complete English dialogue without clipping/truncation or overlapping Chinese voiceover"),
    ("B02", "During Chinese voiceover segments, underlying source film background audio/dialogue is cleanly ducked without distracting speech clash or bleed"),
    ("B03", "Overall loudness and level transitions around voiceover/original_audio switches are smooth and consistent (compliant LUFS, no abrupt pops or volume jumps)"),
    ("B04", "At least 80% of shot cuts align naturally with narration phrasing or visual action beats without mechanical cadence or jarring jump cuts"),
    ("B05", "Major segments throughout the film show the key visual actions/props referenced by the narration rather than padding extensively with generic dialogue shots or unrelated footage"),
    ("B06", "Visual pacing maintains multi-shot flow with no stagnant single shots, repetitive filler loops, or static blanks exceeding 6 seconds"),
    ("B07", "The Chinese voiceover exhibits clear phrasing/stress and expressive tone fitting a classic noir suspense film (not flat, robotic monotone reading)"),
    ("B08", "Spoken Chinese voiceover timing remains tightly synchronized with burned-in subtitle onset and offset throughout the film"),
    ("B09", "Burned-in subtitles are high-contrast and clearly legible, single-line centered without clipping/overflow, and free of overlapping text layers"),
    ("B10", "Bilingual Chinese/English subtitles during original_audio windows are cleanly styled and visually differentiated from narration subtitles by position, color, or hierarchy"),
]

PROMPT_TEMPLATE = """You are an extremely strict senior film editor and audiovisual QC director. Watch the attached full-film preview video with audio (~10 fps), review the objective diagnostics summary below, and assign a strict binary boolean verdict (`true` or `false`; err on the side of strictness) to each of the 10 atomic audiovisual production criteria.

### Scoring Rules
- These 10 items are equal-weight binary atomic checks (`true` = 1 pt, `false` = 0 pts; no partial credit).
- Assign `true` ONLY when the rendered film **consistently and verifiably satisfies** the criterion across the entire video; if there are clear weaknesses, robotic delivery, extensive filler padding, or repeated transition/subtitle defects, that item MUST be `false`.

### Objective Metrics Summary (reference only; base your verdict on what you actually see and hear in the video)
{summary_json}

### 10-Item Binary Checklist
{items_text}

Return a strictly valid JSON object (no Markdown code fences):
{{
  "whole_film_viewer_recap": "Concise overall audiovisual production quality summary (under 100 words)",
  "binary_items": {{
    "B01": {{"pass": false, "reason": "Concrete evidence with video timestamps or windows"}},
    "B02": {{"pass": false, "reason": "..."}},
    "B03": {{"pass": false, "reason": "..."}},
    "B04": {{"pass": false, "reason": "..."}},
    "B05": {{"pass": false, "reason": "..."}},
    "B06": {{"pass": false, "reason": "..."}},
    "B07": {{"pass": false, "reason": "..."}},
    "B08": {{"pass": false, "reason": "..."}},
    "B09": {{"pass": false, "reason": "..."}},
    "B10": {{"pass": false, "reason": "..."}}
  }}
}}"""


def load_run_data(eval_dir: Path) -> dict:
    loc = json.loads((eval_dir / "localization-score.json").read_text(encoding="utf-8"))
    raw = json.loads((eval_dir / "score.json").read_text(encoding="utf-8"))
    aud_path = eval_dir / "score-adopted-audit1.json"
    aud = json.loads(aud_path.read_text(encoding="utf-8")) if aud_path.exists() else {}

    segs = loc["segments"]
    # Dual-threshold ActivityNet-aligned IoU * order multiplier: 0.5 * (R@IoU>=0.50 + R@IoU>=0.70)
    iou_vals = [float(s["iou"]) * float(s.get("ord_mult", 1.0)) for s in segs]
    r_at_50 = sum(1 for x in iou_vals if x >= 0.50) / max(1, len(iou_vals))
    r_at_70 = sum(1 for x in iou_vals if x >= 0.70) / max(1, len(iou_vals))
    mean_iou_ord = 0.5 * (r_at_50 + r_at_70)
    mean_raw_iou = sum(iou_vals) / max(1, len(iou_vals))

    # Completeness C & Deterministic Verification V (respect audit1 if present)
    c_val = float(aud.get("completeness_C", raw["completeness_C"]))
    v_val = float(aud.get("verification_V_adopted", aud.get("verification_V", raw["verification_V"])))

    # Strict 3-in-1 duration-weighted binary pass rate (respect audit1 if present)
    if "strict_3in1_stats_adopted" in aud:
        pass_rate_3in1 = float(aud["strict_3in1_stats_adopted"]["pass_rate"])
    elif "visual_audit" in aud and "passed_segments_adopted" in aud["visual_audit"]:
        sr = aud.get("segment_realization", [])
        tot_d = sum(float(x.get("duration_s", 1.0)) for x in sr)
        pass_d = sum(
            float(x.get("duration_s", 1.0))
            for x in sr
            if x.get("adopted_binary_pass", x.get("binary_pass", 0))
        )
        pass_rate_3in1 = pass_d / max(1.0, tot_d)
    else:
        pass_rate_3in1 = float(raw["strict_3in1_stats"]["pass_rate"])

    preview_mp4 = eval_dir / "whole_preview_compact.mp4"
    if not preview_mp4.is_file():
        raise FileNotFoundError(f"Missing preview video: {preview_mp4}")

    return {
        "loc": loc,
        "raw": raw,
        "aud": aud,
        "mean_iou_ord": mean_iou_ord,
        "mean_raw_iou": mean_raw_iou,
        "r_at_50": r_at_50,
        "r_at_70": r_at_70,
        "c_val": c_val,
        "v_val": v_val,
        "pass_rate_3in1": pass_rate_3in1,
        "preview_mp4": preview_mp4,
    }

#!/usr/bin/env python3
"""Commentary v3 Gemini Helium Grader:
  S = C * V * (Q_loc_80 + Q_con_10 + Q_prod_bin_10)

- Keeps 80% Objective Pure-IoU Localization (Q_loc_80 = 80 * 0.5 * (R@0.50 + R@0.70)) and C * V unchanged.
- Re-evaluates BOTH Q_con_10 (strict 3-in-1 blind-visual + full-AV window verdicts) AND
  Q_prod_bin_10 (10 binary production checks B01..B10 with deterministic B04/B05 floor overrides)
  using gemini-helium (explicit thinkingLevel='HIGH').
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
CASES_DIR = HERE.parent
COMMON_DIR = HERE.parents[1] / "common"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(COMMON_DIR))

import eval_commentary_v3 as ecv3  # noqa: E402
import eval_v14_trapped_ncp_v2 as ev14  # noqa: E402
import gemini_judge_client as gjc  # noqa: E402

RUBRIC_VERSION = "commentary-v3-obj80-bin20-dualiou-gemini4"


def _eval_one_window(w_dir: Path, eval_dir: Path, segs_by_id: dict[str, dict], out_root: Path, force: bool) -> dict[str, Any]:
    req_c = json.loads((w_dir / "stageB_strict_3in1/request.json").read_text(encoding="utf-8"))
    blind_mp4 = w_dir / "blind_muted_cropped.mp4"
    full_mp4 = w_dir / "full_av.mp4"
    prompt_b = (w_dir / "stageA_blind_visual/request.json").read_text(encoding="utf-8")
    req_b_obj = json.loads(prompt_b)
    b_prompt_txt = req_b_obj["prompt"]
    c_prompt_txt = req_c["prompt"]

    # Turn 1 blind recap on muted+cropped video
    w_out = out_root / w_dir.name
    blind_ans = gjc.call_media(b_prompt_txt, blind_mp4, w_out / "stageA_blind_visual_gemini4", expect_json=True, thinking_level="HIGH", force=force)

    # Inject fresh blind JSON into stageB strict 3-in-1 prompt
    idx = -1
    for marker in ("### Target Final-Script Segments for This Window", "《当前窗口应实现的定稿脚本段落"):
        idx = c_prompt_txt.find(marker)
        if idx != -1:
            break
    assert idx != -1, f"Unexpected stageB prompt format in {w_dir}"
    c_tail = c_prompt_txt[idx:]
    import re
    m = re.search(r"(?:interval|区间) \[([0-9.]+)s,\s*([0-9.]+)s\]", c_prompt_txt)
    ws, we = (float(m.group(1)), float(m.group(2))) if m else (0.0, 0.0)
    c_prompt_new = (
        f"You are an extremely strict professional film editing director auditing a Narrative Commentary Production (NCP) "
        f"output interval [{ws:.1f}s, {we:.1f}s] (00:00 in this clip corresponds to {ws:.1f}s in the final video) under the AgentDirector strict 3-in-1 binary standard.\n"
        f"Attached below are: (1) an independent muted, subtitle-cropped Objective Blind Visual Shot Log; and (2) the target final-script segments and visual verification criteria falling in this window.\n\n"
        f"### Objective Blind Visual Shot Log:\n{json.dumps(blind_ans, ensure_ascii=False, indent=2)}\n\n"
        + c_tail
    )
    cons_ans = gjc.call_media(c_prompt_new, full_mp4, w_out / "stageB_strict_3in1_gemini4", expect_json=True, thinking_level="HIGH", force=force)
    return {"window_name": w_dir.name, "blind": blind_ans, "consistency": cons_ans}


def evaluate_run(eval_dir: Path, force: bool = False) -> dict[str, Any]:
    data = ecv3.load_run_data(eval_dir)
    q_loc_80 = round(80.0 * data["mean_iou_ord"], 4)

    # Re-evaluate all ~55s windows in parallel with Gemini Helium
    win_dirs = sorted([d for d in (eval_dir / "windows").iterdir() if d.is_dir()])
    old_reports = json.loads((eval_dir / "window-strict-3in1-reports.json").read_text(encoding="utf-8"))
    dur_by_sid: dict[str, float] = {}
    for s in data["raw"].get("segment_realization") or []:
        dur_by_sid[s["segment_id"]] = float(s.get("duration_s", 1.0))

    # Build exact duration from score.json or segment_realization
    if not dur_by_sid:
        for s in data["loc"]["segments"]:
            dur_by_sid[s["segment_id"]] = max(1.0, float(s.get("duration_s", 10.0)))

    win_out_root = eval_dir / "windows_gemini4"
    win_results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [ex.submit(_eval_one_window, wd, eval_dir, {}, win_out_root, force) for wd in win_dirs]
        for fut in futs:
            win_results.append(fut.result())

    # Collect per-segment 3-in-1 strict binary pass (all 3 booleans must be True across every window touching segment_id)
    def _strict_bool(val: Any, label: str) -> bool:
        if type(val) is not bool:
            raise ValueError(f"Expected JSON boolean for {label}, got {type(val).__name__}: {val!r}")
        return val

    seg_flags: dict[str, list[bool]] = {}
    for wr in win_results:
        verdicts_list = wr["consistency"].get("segment_verdicts") if isinstance(wr["consistency"], dict) else None
        if not isinstance(verdicts_list, list):
            raise ValueError(f"Window {wr['window_name']} judge response missing 'segment_verdicts' list")
        for sv in verdicts_list:
            if not isinstance(sv, dict):
                raise ValueError(f"Invalid segment verdict entry in {wr['window_name']}")
            sid = str(sv.get("segment_id", "")).upper()
            if not sid:
                continue
            ok3 = (
                _strict_bool(sv.get("visual_coverage"), f"{sid}.visual_coverage")
                and _strict_bool(sv.get("no_padding_or_wrong_shot"), f"{sid}.no_padding_or_wrong_shot")
                and _strict_bool(sv.get("temporal_sync"), f"{sid}.temporal_sync")
            )
            seg_flags.setdefault(sid, []).append(ok3)

    tot_d = 0.0
    pass_d = 0.0
    passed_count = 0
    for sid, dur in dur_by_sid.items():
        flags = seg_flags.get(sid)
        ok = bool(flags) and all(flags)
        tot_d += dur
        if ok:
            pass_d += dur
            passed_count += 1
    pass_rate_3in1 = pass_d / max(1.0, tot_d)
    q_con_10 = round(10.0 * pass_rate_3in1, 4)

    summary_ctx = {
        "material_version": data["raw"].get("material_version"),
        "duration_s": data["raw"].get("duration_s"),
        "q_loc_pure_iou_pct": round(100.0 * data["mean_iou_ord"], 2),
        "strict_3in1_pass_rate_pct": round(100.0 * pass_rate_3in1, 2),
        "verification_V": data["v_val"],
        "det_verification": data["raw"].get("deterministic_verification"),
    }
    items_text = "\n".join(f"- `{bid}`: {desc}" for bid, desc in ecv3.PROD_ITEMS_SPEC)
    prompt_prod = ecv3.PROMPT_TEMPLATE.format(summary_json=json.dumps(summary_ctx, ensure_ascii=False, indent=2), items_text=items_text)

    judge_dir = eval_dir / "stageD_binary10_gemini4"
    resp = gjc.call_media(prompt_prod, data["preview_mp4"], judge_dir, expect_json=True, thinking_level="HIGH", force=force)

    b_in = resp.get("binary_items") if isinstance(resp, dict) else None
    if not isinstance(b_in, dict):
        raise ValueError("Production judge response missing 'binary_items' object")
    binary_breakdown = {}
    q_prod_bin_10 = 0
    for bid, desc in ecv3.PROD_ITEMS_SPEC:
        entry = b_in.get(bid)
        if not isinstance(entry, dict):
            raise ValueError(f"Production judge response missing item {bid}")
        passed = _strict_bool(entry.get("pass"), f"binary_items.{bid}.pass")
        note_extra = ""
        if bid == "B04" and passed and data["r_at_50"] < 0.80:
            passed = False
            note_extra = f" [det-override: R@0.50={data['r_at_50']:.2%} < 80%]"
        if bid == "B05" and passed and pass_rate_3in1 < 0.85:
            passed = False
            note_extra = f" [det-override: strict_3in1={pass_rate_3in1:.2%} < 85%]"
        pts = 1 if passed else 0
        q_prod_bin_10 += pts
        binary_breakdown[bid] = {"description": desc, "pass": passed, "points": pts, "reason": str(entry.get("reason", "")) + note_extra}

    raw_quality = round(q_loc_80 + q_con_10 + float(q_prod_bin_10), 4)
    final_score = round(data["c_val"] * data["v_val"] * raw_quality, 4)
    out = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "material_version": data["raw"].get("material_version"),
        "rubric_version": RUBRIC_VERSION,
        "formula": "S = C * V * (Q_loc_80 + Q_con_10 + Q_prod_bin_10)",
        "judge": {"model": "gemini-helium", "thinkingLevel": "HIGH"},
        "completeness_C": data["c_val"],
        "verification_V": data["v_val"],
        "mean_pure_iou_ord": round(data["mean_iou_ord"], 6),
        "strict_3in1_pass_rate": round(pass_rate_3in1, 6),
        "strict_3in1_segments_passed": f"{passed_count}/{len(dur_by_sid)}",
        "raw_quality_score": raw_quality,
        "score": final_score,
        "components": {"q_loc_80": q_loc_80, "q_con_10": q_con_10, "q_prod_bin_10": float(q_prod_bin_10)},
        "production_binary_items": binary_breakdown,
        "whole_film_viewer_recap": resp.get("whole_film_viewer_recap", ""),
    }
    (eval_dir / "score-v3-gemini4.json").write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    for d in getattr(ecv3, "DEFAULT_EVAL_DIRS", []):
        res = evaluate_run(d, force=args.force)
        print(
            f"[{res['material_version']} | {d.parent.name}] score={res['score']:.4f} "
            f"(loc80={res['components']['q_loc_80']:.2f}, con10={res['components']['q_con_10']:.2f} [{res['strict_3in1_segments_passed']}], prod10={res['components']['q_prod_bin_10']}/10)",
            flush=True,
        )


if __name__ == "__main__":
    main()

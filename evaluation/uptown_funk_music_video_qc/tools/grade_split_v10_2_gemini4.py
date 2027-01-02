#!/usr/bin/env python3
"""Music2MV v10.2 Grader: Pure Binary Hungarian 1-to-1 + R_bin * P_bin + Gemini Helium Text Judge.

Upgrades over v10.1 (preserving all v10 and v10.1 files untouched):
- Removes continuous tIoU multiplicative discount (per user decision: defect detection within +-2.0s tolerance is sufficient).
- Hungarian 1-to-1 optimal bipartite assignment (`scipy.optimize.linear_sum_assignment`):
    matched pair credit = 1.0 exactly (tiny 1e-4 * tIoU_raw used purely for tie-breaking among competing checks).
- Tri-axis weighted binary recall:
    R_bin = 0.40 * (vis_matched / vis_gt) + 0.25 * (aud_matched / aud_gt) + 0.35 * (av_matched / av_gt)
- Binary precision:
    P_bin = matched_count / (matched_count + unsupported_count)
- Score = 100.0 * R_bin * P_bin
- Judge: gemini-helium (explicit thinkingLevel=HIGH).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from scipy.optimize import linear_sum_assignment

TOOLS_DIR = Path(__file__).resolve().parent
EVAL_DIR = TOOLS_DIR.parent
ROOT = EVAL_DIR
COMMON_DIR = EVAL_DIR.parent / "common"
sys.path.insert(0, str(COMMON_DIR))
sys.path.insert(0, str(TOOLS_DIR))
# common path inserted above

import grade_split_v10 as g10  # noqa: E402
import grade_split_v10_hungarian as g10_1  # noqa: E402
import gemini_judge_client as gjc  # noqa: E402

RUBRIC_VERSION = "music2mv-v10.2-hungarian-bin-rp-gemini4"
AXIS_WEIGHTS = {"visual": 0.40, "audio": 0.25, "av_joint": 0.35}
TEMP_PAD_S = 2.0


def hungarian_bin_score(
    sid: str,
    gold: dict[str, Any],
    checks: list[dict[str, Any]],
    vote: dict[str, Any],
    duration_s: float,
) -> dict[str, Any]:
    src = gold["sources"][0] if "sources" in gold else gold
    events = src["general_events"]

    if not isinstance(vote, dict) or not isinstance(vote.get("pair_matches"), list):
        raise ValueError("Judge vote must be a JSON object with a 'pair_matches' list")
    pair_vote = {}
    for row in vote["pair_matches"]:
        if not isinstance(row, dict):
            raise ValueError("Each entry in pair_matches must be a JSON object")
        cid = str(row.get("check_id", "")).strip()
        rid = str(row.get("root_id", "")).strip()
        if cid and rid:
            match_val = row.get("match")
            if type(match_val) is not bool:
                raise ValueError(f"Expected JSON boolean 'match' for ({cid}, {rid}), got {type(match_val).__name__}")
            pair_vote[(cid, rid)] = row

    class_by_id = {}
    for row in vote.get("check_classifications", []) or []:
        cid = str(row.get("check_id", "")).strip()
        if cid:
            class_by_id[cid] = row

    n_c, n_g = len(checks), len(events)
    w_mat = np.zeros((n_c, n_g), dtype=float)
    tiou_mat = np.zeros((n_c, n_g), dtype=float)

    for i, c in enumerate(checks):
        cid = c["id"]
        c_ivs = c["_parsed_ivs"]
        for j, ev in enumerate(events):
            rid = ev["id"]
            g_ivs = g10_1._gt_ivs(ev, duration_s)
            if not g10_1.has_temporal_proximity(c_ivs, g_ivs, duration_s, pad_s=TEMP_PAD_S):
                continue
            pv = pair_vote.get((cid, rid))
            if not pv or pv["match"] is not True:
                continue
            if ev.get("requires_audio", False) or ev["modality_group"] in ("audio", "av_joint"):
                aud_txt = f"{c.get('audio_evidence', '')} {c.get('finding', '')} {c.get('reason', '')}".strip()
                if len(aud_txt) < 4:
                    continue
            tiou = g10_1.compute_tiou(c_ivs, g_ivs)
            tiou_mat[i, j] = tiou
            # Exact binary match credit 1.0; infinitesimal tIoU tie-breaker only
            w_mat[i, j] = 1.0 + 1e-4 * tiou

    matched_rows = []
    matched_c_indices = set()
    matched_by_root = {}

    if n_c > 0 and n_g > 0:
        row_ind, col_ind = linear_sum_assignment(-w_mat)
        for i, j in zip(row_ind, col_ind):
            if w_mat[i, j] <= 0.0:
                continue
            cid = checks[i]["id"]
            rid = events[j]["id"]
            matched_c_indices.add(i)
            entry = {
                "check_id": cid,
                "root_id": rid,
                "modality_group": events[j]["modality_group"],
                "tiou_raw": round(float(tiou_mat[i, j]), 4),
                "credit": 1.0,
                "reason": str(pair_vote.get((cid, rid), {}).get("reason", "")),
            }
            matched_rows.append(entry)
            matched_by_root[rid] = entry

    unsupported, duplicate, uncertain = [], [], []
    for i, c in enumerate(checks):
        if i in matched_c_indices:
            continue
        cid = c["id"]
        cls_info = class_by_id.get(cid, {})
        st = str(cls_info.get("status", "uncertain")).strip().lower()
        reason = str(cls_info.get("reason", "")).strip()
        if st == "unsupported":
            unsupported.append({"check_id": cid, "reason": reason})
        elif st in ("duplicate", "matchable"):
            duplicate.append({"check_id": cid, "reason": reason or "Lost 1-to-1 Hungarian tiebreak"})
        else:
            uncertain.append({"check_id": cid, "reason": reason})

    axes = {}
    for ax in ("visual", "audio", "av_joint"):
        ax_roots = [ev["id"] for ev in events if ev["modality_group"] == ax]
        cnt = len(ax_roots)
        mc = sum(1 for r in ax_roots if r in matched_by_root)
        pct = round(100.0 * mc / cnt, 4) if cnt else 0.0
        axes[ax] = {"matched_count": mc, "gold_count": cnt, "pct": pct, "weight": AXIS_WEIGHTS[ax]}

    r_bin = (
        AXIS_WEIGHTS["visual"] * (axes["visual"]["pct"] / 100.0)
        + AXIS_WEIGHTS["audio"] * (axes["audio"]["pct"] / 100.0)
        + AXIS_WEIGHTS["av_joint"] * (axes["av_joint"]["pct"] / 100.0)
    )
    denom = len(matched_rows) + len(unsupported)
    p_bin = (len(matched_rows) / denom) if denom > 0 else 0.0
    score = round(100.0 * r_bin * p_bin, 2)
    mean_tiou = (sum(m["tiou_raw"] for m in matched_rows) / len(matched_rows)) if matched_rows else 0.0

    return {
        "rubric_version": RUBRIC_VERSION,
        "source_id": sid,
        "layer0_passed": True,
        "score": score,
        "r_bin_pct": round(100.0 * r_bin, 4),
        "p_bin_pct": round(100.0 * p_bin, 4),
        "mean_matched_tiou_raw": round(mean_tiou, 4),
        "matched_count": len(matched_rows),
        "gold_count": len(events),
        "unsupported_count": len(unsupported),
        "duplicate_count": len(duplicate),
        "uncertain_count": len(uncertain),
        "axes": axes,
        "matches": matched_rows,
        "unsupported": unsupported,
        "duplicate": duplicate,
        "uncertain": uncertain,
    }


def evaluate_packet(sid: str, base_dir: Path, review: dict[str, Any], out_dir: Path, force: bool = False) -> dict[str, Any]:
    gold = json.loads((base_dir / "gold.json").read_text(encoding="utf-8"))
    src = gold["sources"][0] if "sources" in gold else gold
    duration_s = float(src.get("duration_s", 300.0))

    out_dir.mkdir(parents=True, exist_ok=True)
    score_path = out_dir / "score-hungarian-gemini4.json"

    ok_l0, checks, l0_errs = g10_1.layer0_validate(review, sid, duration_s)
    if not ok_l0:
        res = {"rubric_version": RUBRIC_VERSION, "source_id": sid, "layer0_passed": False, "layer0_errors": l0_errs, "score": 0.0}
        score_path.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return res

    prompt, pairs = g10_1.build_text_prompt(sid, gold, checks, str(review.get("report_text", "")), duration_s)
    judge_dir = out_dir / "judge-gemini4-text"
    prompt_sha = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    sha_path = judge_dir / "prompt.sha256"
    cached_sha = sha_path.read_text(encoding="utf-8").strip() if sha_path.is_file() else ""
    effective_force = force or (cached_sha != prompt_sha)
    vote = gjc.call_text(prompt, judge_dir, expect_json=True, thinking_level="HIGH", force=effective_force)
    judge_dir.mkdir(parents=True, exist_ok=True)
    sha_path.write_text(prompt_sha + "\n", encoding="utf-8")
    res = hungarian_bin_score(sid, gold, checks, vote, duration_s)
    res["judge"] = {"model": "gemini-helium", "mode": "text-only", "thinkingLevel": "HIGH", "plausible_pairs_evaluated": len(pairs)}
    res["evaluated_at"] = datetime.now(timezone.utc).isoformat()
    score_path.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return res


def calibrate_mv(sid: str, force: bool = False) -> None:
    base_dir = ROOT / f"eval-{sid}"
    gold = json.loads((base_dir / "gold.json").read_text(encoding="utf-8"))
    controls = [
        ("complete_oracle", lambda r: r["score"] == 100.0, "score == 100.0"),
        ("visual_only_muted", lambda r: abs(r["score"] - 40.0) < 0.01, "score == 40.0"),
        ("audio_only_blind", lambda r: abs(r["score"] - 25.0) < 0.01, "score == 25.0"),
        ("human_false_only", lambda r: r["score"] == 0.0 and r["matched_count"] == 0 and r["unsupported_count"] > 0, "score == 0.0"),
    ]
    rows = []
    for cname, cond, desc in controls:
        review = g10.build_control_review(sid, gold, cname, base_dir)
        out_dir = base_dir / "calibration-hungarian-gemini4" / cname
        res = evaluate_packet(sid, base_dir, review, out_dir, force=force)
        ok = bool(cond(res))
        ax = res["axes"]
        print(
            f"[{sid} | {cname:20s}] score={res['score']:6.2f} axes=({ax['visual']['pct']:.1f}/{ax['audio']['pct']:.1f}/{ax['av_joint']['pct']:.1f}) "
            f"unsup={res['unsupported_count']} ok={ok}",
            flush=True,
        )
        assert ok, f"Calibration failed for {sid} {cname}: {res}"
        rows.append({"control": cname, "requirement": desc, "score": res["score"], "ok": ok})
    (base_dir / "calibration-hungarian-gemini4/validation.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    raise SystemExit("Use evaluation/uptown_funk_music_video_qc/tools/evaluate.py to score a submission.")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Longfilm OmniCaption v2.2 Grader: Layer 0 + 30% tIoU + 70% Standard 1x Atomic Event F1 + Gemini Helium.

Upgrades over v2.1 (preserving all v2 & v2.1 files untouched):
- Removes the arbitrary 2x false_assertion penalty -> standard precision P_k = n_sup / (n_sup + n_unsup + n_false).
- Re-evaluates BOTH 6-target atomic event Recall (400 frozen atomic events) AND 6-target Precision/Hallucination Audit
  using gemini-helium (thinkingLevel=HIGH).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
COMMON_DIR = HERE.parents[1] / "common"
sys.path.insert(0, str(HERE))
# prompts/ under HERE
sys.path.insert(0, str(COMMON_DIR))

import pair_v2_score as p2  # noqa: E402
import score_caption_v2_1 as s21  # noqa: E402
from grade_caption import normalize as cap_normalize  # noqa: E402
import gemini_judge_client as gjc  # noqa: E402

RUBRIC_VERSION = "caption-v2.2-tiou30-eventf1-1x-gemini4"
TI_THRESHOLDS = (0.50, 0.70, 0.80, 0.90, 0.95)


def evaluate_recall_gemini4(
    ref_data: dict[str, Any],
    effective_by_tid: dict[str, dict[str, Any]],
    eligible_tids: list[str],
    recall_dir: Path,
    force: bool = False,
) -> dict[str, Any]:
    base_txt = (HERE / "prompts/judge-original.txt").read_text(encoding="utf-8")
    selected_targets = [t for t in ref_data["targets"] if t["target_id"] in eligible_tids]
    if not selected_targets:
        return {"rows": []}

    # Evaluate per-target in parallel so thinking tokens never hit single-call MAX_TOKENS on 400 events
    def eval_one_target(t_obj: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        tid = t_obj["target_id"]
        sub_single = {"targets": [effective_by_tid[tid]]}
        ref_single = {"targets": [t_obj]}
        p_single = (
            base_txt.replace("{events}", json.dumps({tid: t_obj["event"]}, ensure_ascii=False))
            .replace("{caption}", json.dumps(sub_single, ensure_ascii=False))
            + f'''
Adaptation: evaluate target {tid} only. Return {{"targets":{{"{tid}":{{"localization":"correct|incorrect","visual_hits":[0,1],"audio_hits":[0,1],"synergy_hits":[0,1],"miss_reasons":[{{"category":"visual|audio|synergy","index":0,"reason":"short reason","candidate_quote":"..."}}]}}}}}}. Exact arrays matching lengths visual={len(t_obj["event"]["visual_events"])}, audio={sum(len(v) for v in t_obj["event"]["audio_events"].values())} (speech then music then sfx), synergy={len(t_obj["event"]["synergistic_events"])}; no nulls, no padding. Make the best supported semantic judgment against this fixed GT. Incorrect scene means all events miss.'''
        )
        for attempt in range(1, 4):
            dest = recall_dir / tid / f"format-attempt-{attempt}"
            vote = gjc.call_text(p_single, dest, expect_json=True, thinking_level="HIGH", force=force)
            try:
                p2.cap_calculate(ref_single, vote)
                return tid, vote["targets"][tid]
            except Exception as exc:
                (dest / "validation-error.json").write_text(json.dumps({"error": str(exc)}, ensure_ascii=False), encoding="utf-8")
        raise RuntimeError(f"Gemini 4 recall failed validation for {tid} in {recall_dir}")

    merged_targets = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(eval_one_target, t) for t in selected_targets]
        for fut in futs:
            tid, tobj = fut.result()
            merged_targets[tid] = tobj

    merged_vote = {"targets": merged_targets}
    calc = p2.cap_calculate({"targets": selected_targets}, merged_vote)
    (recall_dir / "recall_gemini4.json").write_text(json.dumps(calc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return calc


def _audit_target_precision(tid: str, gt: dict[str, Any], cap_text: str, out_dir: Path, force: bool) -> dict[str, Any]:
    prompt = s21.HALLUCINATION_PROMPT.format(
        tid=tid,
        gt_json=json.dumps(gt["event"], ensure_ascii=False, indent=2),
        caption_text=cap_text,
    )
    for attempt in range(1, 4):
        audit_dir = out_dir / (f"precision_gemini4_{tid}" if attempt == 1 else f"precision_gemini4_{tid}_retry{attempt}")
        vote = gjc.call_text(prompt, audit_dir, expect_json=True, thinking_level="HIGH", force=force)
        if isinstance(vote, dict) and isinstance(vote.get("claims"), list):
            return vote
    raise RuntimeError(f"Precision judge response missing valid 'claims' list for {tid}")


def evaluate_model(
    name: str,
    captions_path: Path,
    ref_data: dict[str, Any],
    out_dir: Path,
    prior_score: float | None = None,
    force: bool = False,
    oracle_mode: bool = False,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    target_ids = [t["target_id"] for t in ref_data["targets"]]
    gt_by_id = {t["target_id"]: t for t in ref_data["targets"]}
    try:
        preds, dup_ids = s21.load_captions_with_duplicates(captions_path)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        res = {"rubric_version": RUBRIC_VERSION, "model": name, "layer0_passed": False, "layer0_errors": [f"unparseable captions file: {exc}"], "score": 0.0}
        (out_dir / "result_v2_2_gemini4.json").write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return res

    per_target, l0_errs = s21.validate_targets(preds, target_ids, duplicate_ids=dup_ids)
    any_usable = any(info["valid_time"] for info in per_target.values())
    if not any_usable:
        res = {"rubric_version": RUBRIC_VERSION, "model": name, "layer0_passed": False, "layer0_errors": l0_errs, "score": 0.0}
        (out_dir / "result_v2_2_gemini4.json").write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return res

    tiou_by_tid: dict[str, float] = {}
    content_eligible: list[str] = []
    effective_by_tid: dict[str, dict[str, Any]] = {}
    for tid in target_ids:
        info = per_target[tid]
        gt = gt_by_id[tid]
        if info["valid_time"]:
            tiou = s21.compute_tiou(info["start_s"], info["end_s"], float(gt["source_start_s"]), float(gt["source_end_s"]))
        else:
            tiou = 0.0
        tiou_by_tid[tid] = tiou
        effective_by_tid[tid] = {
            "target_id": tid,
            "start_s": info["start_s"],
            "end_s": info["end_s"],
            "caption": info["effective_caption"],
        }
        if info["valid_time"] and tiou >= 0.50 and info["has_text"] and not info["duplicate_text"]:
            content_eligible.append(tid)

    rec_by_tid: dict[str, dict[str, Any]] = {}
    if not oracle_mode and content_eligible:
        rec_res = evaluate_recall_gemini4(ref_data, effective_by_tid, content_eligible, out_dir / "recall_gemini4", force=force)
        for row in rec_res["rows"]:
            rec_by_tid[row["target_id"]] = row

    # Parallel precision audits for eligible targets with tIoU >= 0.50 and non-empty unique text
    prec_votes: dict[str, dict[str, Any]] = {}
    if not oracle_mode and content_eligible:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            futs = {
                tid: ex.submit(_audit_target_precision, tid, gt_by_id[tid], per_target[tid]["effective_caption"], out_dir, force)
                for tid in content_eligible
            }
            for tid, fut in futs.items():
                prec_votes[tid] = fut.result()

    rows_out = []
    for tid in target_ids:
        gt = gt_by_id[tid]
        info = per_target[tid]
        gs, ge = float(gt["source_start_s"]), float(gt["source_end_s"])
        ps, pe = info["start_s"], info["end_s"]
        tiou = tiou_by_tid[tid]
        loc_score = sum(1.0 for th in TI_THRESHOLDS if tiou >= th) / len(TI_THRESHOLDS) if info["valid_time"] else 0.0

        if oracle_mode:
            recall, prec = (1.0, 1.0) if (info["valid_time"] and info["has_text"] and not info["duplicate_text"]) else (0.0, 0.0)
            n_sup, n_unsup, n_false = (10, 0, 0) if recall == 1.0 else (0, 0, 0)
            f1 = 1.0 if (tiou >= 0.50 and recall == 1.0) else 0.0
            claims = []
        elif tid not in content_eligible:
            recall, prec, f1 = 0.0, 0.0, 0.0
            n_sup = n_unsup = n_false = 0
            claims = []
        else:
            recall = float(rec_by_tid[tid]["total_recall"])
            cap_text = info["effective_caption"]
            vote = prec_votes[tid]
            if not isinstance(vote, dict) or not isinstance(vote.get("claims"), list):
                raise RuntimeError(f"Precision judge response missing valid 'claims' list for {tid}")
            claims = []
            n_sup = n_unsup = n_false = 0
            for cl in vote["claims"]:
                st = str(cl.get("status", "unsupported")).strip().lower()
                qt = str(cl.get("quote", "")).strip()
                if st == "false_assertion":
                    if qt and (qt in cap_text or qt[:12] in cap_text):
                        n_false += 1
                    else:
                        st = "unsupported"
                        n_unsup += 1
                elif st == "supported":
                    n_sup += 1
                else:
                    st = "unsupported"
                    n_unsup += 1
                claims.append({"quote": qt, "status": st, "reason": cl.get("reason", "")})

            # Standard 1x precision
            denom = n_sup + n_unsup + n_false
            prec = (n_sup / denom) if denom > 0 else 0.0
            f1 = (2.0 * prec * recall / (prec + recall)) if (prec + recall) > 0.0 else 0.0

        target_score = 100.0 * (0.30 * loc_score + 0.70 * f1)
        rows_out.append({
            "target_id": tid,
            "gt_interval": [gs, ge],
            "pred_interval": [ps, pe] if info["valid_time"] else None,
            "target_errors": info["errors"],
            "tiou": round(tiou, 4),
            "loc_score_pct": round(100.0 * loc_score, 2),
            "recall_pct": round(100.0 * recall, 2),
            "precision_pct": round(100.0 * prec, 2),
            "event_f1_pct": round(100.0 * f1, 2),
            "claims_summary": {"supported": n_sup, "unsupported": n_unsup, "false_assertion": n_false},
            "target_score": round(target_score, 4),
            "claims": claims,
        })

    mean_score = round(sum(r["target_score"] for r in rows_out) / len(target_ids), 4)
    res = {
        "rubric_version": RUBRIC_VERSION,
        "formula": "mean_over_6_targets(100 * (0.30 * multi_thresh_tIoU + 0.70 * F1_1x_if_tIoU>=0.50))",
        "model": name,
        "layer0_passed": True,
        "layer0_warnings": l0_errs,
        "score": mean_score,
        "mean_tiou": round(sum(r["tiou"] for r in rows_out) / len(target_ids), 4),
        "mean_loc_pct": round(sum(r["loc_score_pct"] for r in rows_out) / len(target_ids), 2),
        "mean_event_f1_pct": round(sum(r["event_f1_pct"] for r in rows_out) / len(target_ids), 2),
        "total_false_assertions": sum(r["claims_summary"]["false_assertion"] for r in rows_out),
        "judge": {"model": "gemini-helium", "thinkingLevel": "HIGH", "mode": "recall(400_atoms) + precision(1x_verbatim)"},
        "rows": rows_out,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    }
    (out_dir / "result_v2_2_gemini4.json").write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return res


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--captions", required=True, type=Path, help="Path to submission output/captions.json")
    ap.add_argument("--ref", type=Path, default=HERE.parent / "gt/reference.json", help="Path to reference.json")
    ap.add_argument("--out", required=True, type=Path, help="Evaluation output directory")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    ref_data = json.loads(args.ref.resolve().read_text(encoding="utf-8-sig"))
    res = evaluate_model("candidate", args.captions.resolve(), ref_data, args.out.resolve(), force=args.force)
    print(json.dumps({
        "rubric_version": res["rubric_version"],
        "layer0_passed": res["layer0_passed"],
        "mean_tiou": res.get("mean_tiou"),
        "mean_loc_pct": res.get("mean_loc_pct"),
        "mean_event_f1_pct": res.get("mean_event_f1_pct"),
        "score": res["score"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

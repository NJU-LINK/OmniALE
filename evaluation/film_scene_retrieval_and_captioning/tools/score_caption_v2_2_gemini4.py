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


def evaluate_recall_gemini4(ref_data: dict[str, Any], captions_path: Path, recall_dir: Path, force: bool = False) -> dict[str, Any]:
    raw_sub = json.loads(captions_path.read_text(encoding="utf-8-sig"))
    sub = cap_normalize(raw_sub)
    base_txt = (HERE / "prompts/judge-original.txt").read_text(encoding="utf-8")

    # Evaluate per-target in parallel so thinking tokens never hit single-call MAX_TOKENS on 400 events
    def eval_one_target(t_obj: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        tid = t_obj["target_id"]
        sub_single = {"targets": [x for x in (sub.get("targets") or []) if str(x.get("target_id", "")).upper() == tid]} if isinstance(sub.get("targets"), list) else {tid: sub.get(tid, {})}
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
        futs = [ex.submit(eval_one_target, t) for t in ref_data["targets"]]
        for fut in futs:
            tid, tobj = fut.result()
            merged_targets[tid] = tobj

    merged_vote = {"targets": merged_targets}
    calc = p2.cap_calculate(ref_data, merged_vote)
    (recall_dir / "recall_gemini4.json").write_text(json.dumps(calc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return calc


def _audit_target_precision(tid: str, gt: dict[str, Any], cap_text: str, out_dir: Path, force: bool) -> dict[str, Any]:
    prompt = s21.HALLUCINATION_PROMPT.format(
        tid=tid,
        gt_json=json.dumps(gt["event"], ensure_ascii=False, indent=2),
        caption_text=cap_text,
    )
    audit_dir = out_dir / f"precision_gemini4_{tid}"
    return gjc.call_text(prompt, audit_dir, expect_json=True, thinking_level="HIGH", force=force)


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
    preds = s21.load_captions(captions_path)

    l0_ok, l0_errs = s21.layer0_validate(preds, target_ids)
    if not l0_ok:
        res = {"rubric_version": RUBRIC_VERSION, "model": name, "layer0_passed": False, "layer0_errors": l0_errs, "score": 0.0}
        (out_dir / "result_v2_2_gemini4.json").write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return res

    rec_by_tid: dict[str, dict[str, Any]] = {}
    if not oracle_mode:
        # Check if any target has tIoU >= 0.50 before calling recall judge
        any_loc_ok = any(
            s21.compute_tiou(float(preds[tid]["start_s"]), float(preds[tid]["end_s"]), float(gt_by_id[tid]["source_start_s"]), float(gt_by_id[tid]["source_end_s"])) >= 0.50
            for tid in target_ids
        )
        if any_loc_ok:
            rec_res = evaluate_recall_gemini4(ref_data, captions_path, out_dir / "recall_gemini4", force=force)
            for row in rec_res["rows"]:
                rec_by_tid[row["target_id"]] = row

    # Parallel precision audits for tIoU >= 0.50
    prec_votes: dict[str, dict[str, Any]] = {}
    if not oracle_mode:
        todo = [
            tid for tid in target_ids
            if s21.compute_tiou(float(preds[tid]["start_s"]), float(preds[tid]["end_s"]), float(gt_by_id[tid]["source_start_s"]), float(gt_by_id[tid]["source_end_s"])) >= 0.50
        ]
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            futs = {tid: ex.submit(_audit_target_precision, tid, gt_by_id[tid], str(preds[tid]["caption"]), out_dir, force) for tid in todo}
            for tid, fut in futs.items():
                prec_votes[tid] = fut.result()

    rows_out = []
    for tid in target_ids:
        gt = gt_by_id[tid]
        pred = preds[tid]
        gs, ge = float(gt["source_start_s"]), float(gt["source_end_s"])
        ps, pe = float(pred["start_s"]), float(pred["end_s"])
        tiou = s21.compute_tiou(ps, pe, gs, ge)
        loc_score = sum(1.0 for th in TI_THRESHOLDS if tiou >= th) / len(TI_THRESHOLDS)

        if oracle_mode:
            recall, prec = 1.0, 1.0
            n_sup, n_unsup, n_false = 10, 0, 0
            f1 = 1.0 if tiou >= 0.50 else 0.0
            claims = []
        elif tiou < 0.50:
            recall, prec, f1 = 0.0, 0.0, 0.0
            n_sup = n_unsup = n_false = 0
            claims = []
        else:
            recall = float(rec_by_tid[tid]["total_recall"])
            cap_text = str(pred["caption"])
            vote = prec_votes[tid]
            claims = []
            n_sup = n_unsup = n_false = 0
            for cl in vote.get("claims") or []:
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
            "pred_interval": [ps, pe],
            "tiou": round(tiou, 4),
            "loc_score_pct": round(100.0 * loc_score, 2),
            "recall_pct": round(100.0 * recall, 2),
            "precision_pct": round(100.0 * prec, 2),
            "event_f1_pct": round(100.0 * f1, 2),
            "claims_summary": {"supported": n_sup, "unsupported": n_unsup, "false_assertion": n_false},
            "target_score": round(target_score, 4),
            "claims": claims,
        })

    mean_score = round(sum(r["target_score"] for r in rows_out) / len(rows_out), 4)
    res = {
        "rubric_version": RUBRIC_VERSION,
        "formula": "mean_over_6_targets(100 * (0.30 * multi_thresh_tIoU + 0.70 * F1_1x_if_tIoU>=0.50))",
        "model": name,
        "layer0_passed": True,
        "score": mean_score,
        "mean_tiou": round(sum(r["tiou"] for r in rows_out) / len(rows_out), 4),
        "mean_loc_pct": round(sum(r["loc_score_pct"] for r in rows_out) / len(rows_out), 2),
        "mean_event_f1_pct": round(sum(r["event_f1_pct"] for r in rows_out) / len(rows_out), 2),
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
        "mean_tiou_score": res.get("mean_tiou_score"),
        "mean_f1_1x": res.get("mean_f1_1x"),
        "score": res["score"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

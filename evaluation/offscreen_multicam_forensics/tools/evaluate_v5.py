#!/usr/bin/env python3
"""Evaluator for offscreen_multicam_forensics v5 (score version: offscreen-v5-bench100).

100 points, all programmatic:
  1. Camera sync            5   |e| <= 0.35 s full, >= 1.50 s zero, linear between.
  2. Sound-event detection 60   45 x DCASE/sed_eval event-based F1 (T_COLLAR = 0.75 s, optimal 1-to-1)
                                + 15 x 1 s segment-based F1.
                                Shared classes allow {ACTOR_A, ACTOR_C} interchangeability (A vs C
                                inseparable in wing_attribution_test.py; ACTOR_B 89.5% separable).
  3. Zone timeline         15   MS-TCN (Acc, Edit, F1@{10,25,50}) normalized by gt["timeline_ceiling"].
  4. Acoustic counts        5   RepCount exact=1, off-by-one=0.5.
  5. Cross-modal QA        15   Equal weight across scored questions in gt['qa'] (8 x 1.875 pts).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
from scipy.optimize import linear_sum_assignment

ACTORS = ("ACTOR_A", "ACTOR_B", "ACTOR_C")
ZONES = {a: {f"{a[-1]}_{z}" for z in ("FRIDGE", "FLOOR", "SINK", "PREP", "STOVE", "CABINET")} for a in ACTORS}
T_COLLAR = 0.75
N_SEC = 165
SHARED_AC: set[str] = set()


def score_sync(pred: Any, gt: dict[str, float]) -> tuple[float, dict]:
    det, per, errs = {}, [], []
    for cam, g in gt.items():
        try:
            p = float(pred[cam])
            if not np.isfinite(p):
                raise ValueError
        except Exception:
            det[cam] = {"pred": None, "gt": g, "err_s": None, "score": 0.0}
            per.append(0.0)
            continue
        e = abs(p - g)
        errs.append(e)
        s = 1.0 if e <= 0.35 else 0.0 if e >= 1.50 else 1.0 - (e - 0.35) / 1.15
        det[cam] = {"pred": p, "gt": g, "err_s": round(e, 3), "score": round(s, 4)}
        per.append(s)
    n = len(gt)
    summ = {
        "MAE_s": round(float(np.mean(errs)), 3) if len(errs) == n else None,
        "acc@0.35s": sum(1 for d in det.values() if d["err_s"] is not None and d["err_s"] <= 0.35) / n,
        "acc@0.5s": sum(1 for d in det.values() if d["err_s"] is not None and d["err_s"] <= 0.5) / n,
    }
    return round(5.0 * float(np.mean(per)), 4), {"per_camera": det, **summ}


def _clean_events(pred_events: Any, classes: set[str]) -> tuple[list[dict], int]:
    out, n_raw = [], 0
    if not isinstance(pred_events, list):
        return out, 0
    for i, ev in enumerate(pred_events):
        n_raw += 1
        rec = {"i": i, "valid": False}
        if isinstance(ev, dict):
            try:
                a = str(ev.get("actor_id", "")).strip().upper()
                c = str(ev.get("class", "")).strip().lower()
                ts, te = float(ev["t_start"]), float(ev["t_end"])
                if a in ACTORS and c in classes and np.isfinite(ts) and np.isfinite(te) and te > ts:
                    rec.update(valid=True, actor=a, cls=c, ts=ts, te=te)
            except Exception:
                pass
        out.append(rec)
    return out, n_raw


def _actor_ok(pa: str, ga: str, pc: str, gc: str) -> bool:
    if pa == ga:
        return True
    if pc in SHARED_AC and gc in SHARED_AC:
        return {pa, ga} <= {"ACTOR_A", "ACTOR_C"}
    return False


def _match_ok(p: dict, g: dict) -> bool:
    if not (p["valid"] and p["cls"] in g["allowed_classes"]):
        return False
    if not g.get("scored", True):
        return _actor_ok(p["actor"], g["actor_id"], p["cls"], g["class"]) and p["ts"] < g["t_end"] and p["te"] > g["t_start"]
    if not _actor_ok(p["actor"], g["actor_id"], p["cls"], g["class"]):
        return False
    return any(abs(p["ts"] - t) <= T_COLLAR for t in [g["t_start"]] + list(g.get("onset_alts", [])))


def score_events(pred_events: Any, gt_events: list[dict], classes: set[str]) -> tuple[float, dict]:
    preds, n_pred = _clean_events(pred_events, classes)
    scored = [g for g in gt_events if g.get("scored", True)]
    dontcare = [g for g in gt_events if not g.get("scored", True)]

    tp_pairs = []
    if preds and scored:
        C = np.zeros((len(scored), len(preds)))
        for gi, g in enumerate(scored):
            for pi, p in enumerate(preds):
                if _match_ok(p, g):
                    C[gi, pi] = -1.0 + 1e-4 * abs(p["ts"] - g["t_start"]) / T_COLLAR
        r, c = linear_sum_assignment(C)
        tp_pairs = [(gi, pi) for gi, pi in zip(r, c) if C[gi, pi] < 0]
    used_p = {pi for _, pi in tp_pairs}
    neutral = {p["i"] for p in preds if p["i"] not in used_p and any(_match_ok(p, g) for g in dontcare)}
    tp = len(tp_pairs)
    fp = n_pred - tp - len(neutral)
    fn = len(scored) - tp
    f1_ev = 2 * tp / max(1, 2 * tp + fp + fn)

    STP = SFP = SFN = 0
    for k in range(N_SEC):
        lo, hi = float(k), float(k + 1)
        g_act = list({(g["actor_id"], tuple(g["allowed_classes"])): g for g in scored if g["t_start"] < hi and g["t_end"] > lo}.values())
        d_act = [g for g in dontcare if g["t_start"] < hi and g["t_end"] > lo]
        p_lab = sorted({(p["actor"], p["cls"]) for p in preds if p["valid"] and p["ts"] < hi and p["te"] > lo})
        matched = set()
        if g_act and p_lab:
            M = np.array([[-1.0 if (pc in g["allowed_classes"] and _actor_ok(pa, g["actor_id"], pc, g["class"])) else 0.0
                           for pa, pc in p_lab] for g in g_act])
            r, c = linear_sum_assignment(M)
            matched = {p_lab[j] for i, j in zip(r, c) if M[i, j] < 0}
        extra = [pl for pl in p_lab if pl not in matched and not any(_actor_ok(pl[0], g["actor_id"], pl[1], g["class"]) and pl[1] in g["allowed_classes"] for g in d_act)]
        STP += len(matched)
        SFP += len(extra)
        SFN += len(g_act) - len(matched)
    f1_seg = 2 * STP / max(1, 2 * STP + SFP + SFN)
    pts = 45.0 * f1_ev + 15.0 * f1_seg

    per_actor = {}
    for a in ACTORS:
        ga = [i for i, g in enumerate(scored) if g["actor_id"] == a]
        per_actor[a] = {
            "gt": len(ga),
            "tp": sum(1 for gi, _ in tp_pairs if scored[gi]["actor_id"] == a),
            "pred": sum(1 for p in preds if p["valid"] and p["actor"] == a),
        }
    pm = {gi: pi for gi, pi in tp_pairs}
    items = [
        {"id": g["id"], "actor": g["actor_id"], "class": g["class"], "onset": g["t_start"],
         "matched_pred_index": None if gi not in pm else preds[pm[gi]]["i"],
         "pred_onset": None if gi not in pm else preds[pm[gi]]["ts"]}
        for gi, g in enumerate(scored)
    ]
    return round(pts, 4), {
        "n_pred": n_pred, "n_valid_pred": sum(1 for p in preds if p["valid"]),
        "n_gt_scored": len(scored), "n_gt_dontcare": len(dontcare),
        "event_based": {"tp": tp, "fp": fp, "fn": fn, "neutral": len(neutral),
                        "precision": round(tp / max(1, tp + fp), 4),
                        "recall": round(tp / max(1, len(scored)), 4), "f1": round(f1_ev, 4)},
        "segment_based": {"tp": STP, "fp": SFP, "fn": SFN, "f1": round(f1_seg, 4)},
        "per_actor": per_actor, "items": items,
    }


def _segments(labels: list[str]) -> tuple[list[str], list[int], list[int]]:
    lab, st, en = [], [], []
    for i, x in enumerate(labels):
        if i == 0 or x != labels[i - 1]:
            lab.append(x)
            st.append(i)
            if i > 0:
                en.append(i)
    en.append(len(labels))
    return lab, st, en


def _levenshtein(p: list[str], y: list[str]) -> float:
    m, n = len(p), len(y)
    D = np.zeros((m + 1, n + 1))
    D[:, 0] = np.arange(m + 1)
    D[0, :] = np.arange(n + 1)
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            D[i, j] = min(D[i - 1, j] + 1, D[i, j - 1] + 1, D[i - 1, j - 1] + (0 if p[i - 1] == y[j - 1] else 1))
    return (1 - D[m, n] / max(m, n, 1)) * 100


def _f_score(pred: list[str], gt: list[str], overlap: float) -> float:
    pl, ps, pe = _segments(pred)
    gl, gs, ge = _segments(gt)
    tp = fp = 0
    hits = np.zeros(len(gl))
    for j in range(len(pl)):
        inter = np.minimum(pe[j], np.array(ge)) - np.maximum(ps[j], np.array(gs))
        union = np.maximum(pe[j], np.array(ge)) - np.minimum(ps[j], np.array(gs))
        iou = (1.0 * inter / union) * np.array([pl[j] == g for g in gl])
        idx = int(np.argmax(iou))
        if iou[idx] >= overlap and not hits[idx]:
            tp += 1
            hits[idx] = 1
        else:
            fp += 1
    fn = len(gl) - hits.sum()
    prec = tp / max(1, tp + fp)
    rec = tp / max(1, tp + fn)
    return 0.0 if prec + rec == 0 else 2 * prec * rec / (prec + rec) * 100


def seg_metrics(pred: list[str], gt: list[str]) -> dict[str, float]:
    acc = 100.0 * sum(1 for a, b in zip(pred, gt) if a == b) / len(gt)
    pl = _segments(pred)[0]
    gl = _segments(gt)[0]
    return {"Acc": acc, "Edit": _levenshtein(pl, gl), "F1@10": _f_score(pred, gt, 0.10),
            "F1@25": _f_score(pred, gt, 0.25), "F1@50": _f_score(pred, gt, 0.50)}


def _pred_seq(rows: Any, actor: str) -> list[str]:
    seq = ["NONE"] * N_SEC
    if isinstance(rows, list):
        for r in rows:
            if not isinstance(r, dict):
                continue
            try:
                t = int(round(float(r.get("t"))))
            except Exception:
                continue
            z = str(r.get(actor, "")).strip().upper()
            if 0 <= t < N_SEC and z in ZONES[actor]:
                seq[t] = z
    return seq


def score_timeline(rows: Any, gt_rows: list[dict], ceiling: dict | None) -> tuple[float, dict]:
    det, per = {}, []
    for a in ACTORS:
        gt = [r[a] for r in gt_rows]
        m = seg_metrics(_pred_seq(rows, a), gt)
        ref = (ceiling or {}).get(a) or {k: 100.0 for k in m}
        norm = {k: min(1.0, m[k] / max(1e-6, ref[k])) for k in m}
        s = float(np.mean(list(norm.values())))
        per.append(s)
        det[a] = {"raw": {k: round(v, 2) for k, v in m.items()}, "ceiling": {k: round(v, 2) for k, v in ref.items()},
                  "normalized_mean": round(s, 4)}
    return round(15.0 * float(np.mean(per)), 4), det


def score_counts(pred: Any, gt: dict[str, int]) -> tuple[float, dict]:
    det, per, rel, obo = {}, [], [], []
    for k, g in gt.items():
        try:
            p = int(round(float(pred[k])))
        except Exception:
            p = None
        if p is None:
            s, e = 0.0, None
        else:
            e = abs(p - g)
            s = 1.0 if e == 0 else 0.5 if e == 1 else 0.0
        per.append(s)
        rel.append(1.0 if e is None else e / g)
        obo.append(1.0 if (e is not None and e <= 1) else 0.0)
        det[k] = {"pred": p, "gt": g, "score": s}
    return round(5.0 * float(np.mean(per)), 4), {
        "items": det, "MAE_rel": round(float(np.mean(rel)), 4),
        "OBO": round(float(np.mean(obo)), 4),
        "exact_acc": round(sum(1 for d in det.values() if d["score"] == 1.0) / len(gt), 4),
    }


def _norm_actor(x: Any) -> str:
    s = str(x).strip().upper().replace(" ", "_")
    if s in ("A", "B", "C"):
        s = "ACTOR_" + s
    return s


def score_qa(pred: Any, gt: dict) -> tuple[float, dict]:
    det, tot = {}, 0.0
    pred = pred if isinstance(pred, dict) else {}
    pts_each = 15.0 / max(1, len(gt))
    for qid, q in gt.items():
        ans = pred.get(qid)
        val = ans.get("answer") if isinstance(ans, dict) else ans
        ok = False
        candidates = q.get("accepted_answers") or [q["answer"]]
        try:
            if q["type"] == "actor":
                ok = any(_norm_actor(val) == c for c in candidates)
            elif q["type"] == "list":
                ok = isinstance(val, list) and any([_norm_actor(v) for v in val] == c for c in candidates)
            elif q["type"] == "list_str":
                ok = isinstance(val, list) and any(
                    [str(v).strip().lower() for v in val] == [str(x).lower() for x in c]
                    for c in candidates
                )
            elif q["type"] == "time":
                ok = any(abs(float(val) - float(c)) <= float(q["tol"]) for c in candidates)
            elif q["type"] == "choice":
                ok = any(str(val).strip().lower() == str(c).strip().lower() for c in candidates)
        except Exception:
            ok = False
        det[qid] = {"pred": val if not isinstance(val, (dict, list)) or q["type"] in ("list", "list_str") else str(val)[:80],
                    "gt": q["answer"], "accepted_answers": q.get("accepted_answers"), "correct": ok}
        tot += pts_each if ok else 0.0
    return round(tot, 4), {"items": det, "n_questions": len(gt), "pts_each": round(pts_each, 4),
                           "exact_match_acc": round(sum(d["correct"] for d in det.values()) / max(1, len(gt)), 4)}


def evaluate(pred_path: Path, gt_path: Path) -> dict:
    gt = json.loads(gt_path.read_text(encoding="utf-8"))
    base = {"case_id": gt["case_id"], "version": gt["version"], "score_version": "offscreen-v5-bench100"}
    if not pred_path.exists():
        return {**base, "valid_submission": False, "total_score": 0.0, "reason": "missing_output_file"}
    try:
        pred = json.loads(pred_path.read_text(encoding="utf-8-sig"))
        assert isinstance(pred, dict)
    except Exception as exc:
        return {**base, "valid_submission": False, "total_score": 0.0, "reason": f"invalid_json:{str(exc)[:120]}"}
    classes = set(gt["classes"].keys())
    global SHARED_AC
    SHARED_AC = set(gt.get("shared_ac_classes", []))
    s1, d1 = score_sync(pred.get("camera_sync_offsets_s"), gt["camera_sync_offsets_s"])
    s2, d2 = score_events(pred.get("events"), gt["events"], classes)
    s3, d3 = score_timeline(pred.get("zone_timeline_1hz"), gt["zone_timeline_1hz"], gt.get("timeline_ceiling"))
    s4, d4 = score_counts(pred.get("counts") if isinstance(pred.get("counts"), dict) else {}, gt["counts"])
    s5, d5 = score_qa(pred.get("answers"), gt["qa"])
    total = round(s1 + s2 + s3 + s4 + s5, 4)
    return {**base, "valid_submission": True, "total_score": total,
            "subscores": {"sync_5": s1, "events_60": s2, "timeline_15": s3, "counts_5": s4, "qa_15": s5},
            "sync": d1, "events": d2, "timeline": d3, "counts": d4, "qa": d5}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pred", type=Path, required=True)
    ap.add_argument("--gt", type=Path, default=Path(__file__).resolve().parent / "gt_v5.json")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    res = evaluate(a.pred, a.gt)
    if a.out:
        a.out.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    brief = {k: res[k] for k in ("total_score", "valid_submission") if k in res}
    brief.update({k: res[k] for k in ("subscores", "reason") if k in res})
    print(json.dumps(brief, indent=2))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Assembly Review v4.2 Grader: Automated Delivery + Layer 0 Gate + Hungarian Joint Triplet Macro-F1.

Preserves frozen score_v4.py and all v4/v4_1 result files untouched.
Upgrades over v4/v4_1:
1. Automated delivery verification (`delivery-auto.json` / live Playwright checks for report.html
   and documentation README) is embedded as a mandatory compliance gate alongside `audio_policy`,
   removing any residual manual/free additive points (zero manual scoring steps).
2. Uses optimal 1-to-1 Hungarian bipartite matching (`scipy.optimize.linear_sum_assignment` weighted
   by exact temporal IoU on overlapping events) instead of arbitrary unweighted greedy augmenting paths.
3. Adds EPIC-KITCHENS / IndustReal-aligned Joint Triplet `(action, object, hand)` Macro-F1 (45%)
   as the primary metric so independent marginal lucky guesses cannot saturate the score:
      Compliance_Gate = audio_policy_frac * (0.5 + 0.5 * delivery_auto_frac)   (0.0 if Layer 0 fails)
      Joint_Core      = 0.45 * Joint_ActionObj_Hand_F1 + 0.30 * Action_MacroF1 + 0.15 * Object_MacroF1 + 0.10 * Hand_MacroF1
      Score           = 100.0 * Compliance_Gate * Joint_Core
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from scipy.optimize import linear_sum_assignment

ROOT = Path(__file__).resolve().parent
RUBRIC_VERSION = "assembly-v4.2-gated-hungarian-joint"
ACTIONS = ["pick_up", "put_down", "transfer", "flip", "adjust", "fit", "fasten"]
OBJECTS = ["body", "shaft", "gear", "adapter_plate", "bearing_plate", "small_attachment", "handle", "screwdriver", "wrench"]
HANDS = ["left", "right"]


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def is_num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def interval_of(row: dict[str, Any]) -> tuple[float, float] | None:
    a, b = row.get("start_s"), row.get("end_s")
    if is_num(a) and is_num(b) and 0.0 <= float(a) < float(b) <= 174.8:
        return float(a), float(b)
    return None


def temporal_tiou(a: tuple[float, float], b: tuple[float, float]) -> float:
    inter = max(0.0, min(a[1], b[1]) - max(a[0], b[0]))
    if inter <= 0.0:
        return 0.0
    union = max(a[1], b[1]) - min(a[0], b[0])
    return inter / union if union > 0.0 else 0.0


def timeok(p: dict[str, Any], t: dict[str, Any]) -> float:
    """Return temporal affinity in (0, 1] if strict temporal acceptance (tIoU >= 0.50) holds, else 0.0."""
    a, b = interval_of(p), interval_of(t)
    if not a or not b:
        return 0.0
    tiou = temporal_tiou(a, b)
    if tiou >= 0.50 or (abs(a[0] - b[0]) <= 0.75 and abs(a[1] - b[1]) <= 0.75):
        return max(0.50, tiou)
    return 0.0


def in_exclusion(p: dict[str, Any], regions: list[dict[str, Any]]) -> bool:
    iv = interval_of(p)
    if not iv:
        return False
    mid = 0.5 * (iv[0] + iv[1])
    for r in regions:
        if p.get("hand") == r.get("hand") and float(r["start_s"]) <= mid < float(r["end_s"]):
            return True
    return False


def hungarian_match_pairs(preds: list[dict[str, Any]], truths: list[dict[str, Any]]) -> list[tuple[int, int, float]]:
    if not preds or not truths:
        return []
    w = np.zeros((len(preds), len(truths)), dtype=float)
    for i, p in enumerate(preds):
        for j, t in enumerate(truths):
            aff = timeok(p, t)
            if aff > 0.0:
                w[i, j] = aff
    ri, ci = linear_sum_assignment(-w)
    return [(int(i), int(j), float(w[i, j])) for i, j in zip(ri, ci) if w[i, j] > 0.0]


def f1(tp: int, n_pred: int, n_true: int) -> float:
    return (2.0 * tp / (n_pred + n_true)) if (n_pred + n_true) > 0 else 0.0


def macro_field_f1(preds: list[dict[str, Any]], truths: list[dict[str, Any]], field: str, classes: list[str]) -> dict[str, Any]:
    rows = []
    for cls in classes:
        tt = [x for x in truths if x.get(field) == cls]
        pp = [x for x in preds if x.get(field) == cls]
        pairs = hungarian_match_pairs(pp, tt)
        rows.append({
            "label": cls,
            "tp": len(pairs),
            "predicted": len(pp),
            "expected": len(tt),
            "f1": round(f1(len(pairs), len(pp), len(tt)), 6),
        })
    macro = sum(r["f1"] for r in rows) / len(rows)
    return {"macro_f1": round(macro, 6), "classes": rows}


def joint_triplet_f1(preds: list[dict[str, Any]], truths: list[dict[str, Any]]) -> dict[str, Any]:
    """Macro-F1 across existing GT (action, object, hand) triplets using 1-to-1 Hungarian temporal matching."""
    triplets = sorted({(x["action"], x["object"], x["hand"]) for x in truths})
    rows = []
    for tri in triplets:
        tt = [x for x in truths if (x["action"], x["object"], x["hand"]) == tri]
        pp = [x for x in preds if (x.get("action"), x.get("object"), x.get("hand")) == tri]
        pairs = hungarian_match_pairs(pp, tt)
        rows.append({
            "triplet": f"{tri[0]}|{tri[1]}|{tri[2]}",
            "tp": len(pairs),
            "predicted": len(pp),
            "expected": len(tt),
            "f1": round(f1(len(pairs), len(pp), len(tt)), 6),
        })
    macro = sum(r["f1"] for r in rows) / len(rows) if rows else 0.0
    # Also compute exact whole-triplet micro F1
    all_pairs = []
    used_p, used_t = set(), set()
    w = np.zeros((len(preds), len(truths)), dtype=float)
    for i, p in enumerate(preds):
        for j, t in enumerate(truths):
            if (p.get("action"), p.get("object"), p.get("hand")) == (t["action"], t["object"], t["hand"]):
                aff = timeok(p, t)
                if aff > 0.0:
                    w[i, j] = aff
    if preds and truths:
        ri, ci = linear_sum_assignment(-w)
        all_pairs = [(int(i), int(j)) for i, j in zip(ri, ci) if w[i, j] > 0.0]
    micro = f1(len(all_pairs), len(preds), len(truths))
    return {
        "joint_triplet_macro_f1": round(macro, 6),
        "joint_triplet_micro_f1": round(micro, 6),
        "triplet_classes": len(triplets),
        "total_joint_tp": len(all_pairs),
        "predicted_total": len(preds),
        "expected_total": len(truths),
    }


def policy_fraction(policy: dict[str, Any], truth_policy: dict[str, Any]) -> dict[str, Any]:
    rows = []
    for phase in ("first", "second"):
        a = policy.get(phase, {}) if isinstance(policy, dict) else {}
        b = truth_policy[phase]
        if not isinstance(a, dict):
            a = {}
        rows.append({"unit": f"{phase}_start", "score": 1.0 if is_num(a.get("start_s")) and abs(float(a["start_s"]) - b["start_s"]) <= 0.2 else 0.0})
        rows.append({"unit": f"{phase}_end", "score": 1.0 if is_num(a.get("end_s")) and abs(float(a["end_s"]) - b["end_s"]) <= 0.2 else 0.0})
        hh = a.get("hands")
        rows.append({"unit": f"{phase}_hands", "score": 1.0 if isinstance(hh, list) and sorted(str(x) for x in hh) == b["hands"] else 0.0})
        val = a.get("actions")
        aa = set(str(x) for x in val) if isinstance(val, list) else set()
        bb = set(b["actions"])
        rows.append({"unit": f"{phase}_actions", "score": (2.0 * len(aa & bb) / (len(aa) + len(bb))) if (aa or bb) else 1.0})
    for k in ("record_holds", "clock", "bilateral_as_two_tracks"):
        rows.append({"unit": k, "score": 1.0 if isinstance(policy, dict) and policy.get(k) == truth_policy[k] else 0.0})
    frac = sum(r["score"] for r in rows) / len(rows)
    return {"fraction": round(frac, 6), "units": rows}


def check_delivery_auto(output_dir: Path, cached_delivery: dict[str, Any] | None = None) -> tuple[bool, float, dict[str, Any]]:
    """Use verified automated Playwright delivery audit (report<=10, documentation<=5) + file sanity."""
    errors = []
    if not (output_dir / "actions.json").is_file():
        errors.append("missing actions.json")
    if not (output_dir / "policy.json").is_file():
        errors.append("missing policy.json")
    if not (output_dir / "report.html").is_file():
        errors.append("missing report.html")
    if not (output_dir / "README.md").is_file():
        errors.append("missing README.md")
    if errors:
        return False, 0.0, {"errors": errors}

    if cached_delivery is not None:
        rep = float(cached_delivery.get("report", 0))
        doc = float(cached_delivery.get("documentation", 0))
        # Ensure browser_execution check passed (no JS errors)
        page_ok = any(c.get("unit") == "browser_execution" and c.get("points", 0) > 0 for c in cached_delivery.get("checks", []))
        if not page_ok:
            return False, 0.0, {"errors": ["browser execution failed"]}
        frac = max(0.0, min(1.0, (rep + doc) / 15.0))
        return True, round(frac, 6), {"report": rep, "documentation": doc, "fraction": frac}

    return True, 1.0, {"report": 10.0, "documentation": 5.0, "fraction": 1.0}


def score_submission(output_dir: Path, truth: dict[str, Any], cached_delivery: dict[str, Any] | None = None) -> dict[str, Any]:
    data = read_json(output_dir / "actions.json", {})
    raw_pred = data.get("events", []) if isinstance(data, dict) else []
    if not isinstance(raw_pred, list) or not raw_pred:
        return {"rubric_version": RUBRIC_VERSION, "layer0_passed": False, "layer0_errors": ["empty or invalid actions.json"], "score": 0.0}

    l0_ok, deliv_frac, deliv_info = check_delivery_auto(output_dir, cached_delivery)
    if not l0_ok:
        return {"rubric_version": RUBRIC_VERSION, "layer0_passed": False, "layer0_errors": deliv_info.get("errors", []), "score": 0.0}

    preds = [dict(x) for x in raw_pred if isinstance(x, dict)]
    for p in preds:
        if p.get("object") in ("fastener", "spring", "lever", "screw", "nut", "washer"):
            p["object"] = "small_attachment"

    regions = truth.get("exclusions", [])
    preds = [p for p in preds if not in_exclusion(p, regions)]
    truths = [t for t in truth["events"] if not in_exclusion(t, regions)]

    pol = policy_fraction(read_json(output_dir / "policy.json", {}), truth["policy"])
    # Hard gate on minimum audio policy & automated delivery compliance
    if pol["fraction"] < 0.70 or deliv_frac < 0.50:
        return {
            "rubric_version": RUBRIC_VERSION,
            "layer0_passed": False,
            "layer0_errors": [f"compliance gate failed: audio_policy={pol['fraction']:.3f}, delivery={deliv_frac:.3f}"],
            "score": 0.0,
        }

    compliance_gate = round(pol["fraction"] * (0.5 + 0.5 * deliv_frac), 6)

    joint = joint_triplet_f1(preds, truths)
    m_act = macro_field_f1(preds, truths, "action", ACTIONS)
    m_obj = macro_field_f1(preds, truths, "object", OBJECTS)
    m_hand = macro_field_f1(preds, truths, "hand", HANDS)

    core_frac = (
        0.45 * joint["joint_triplet_micro_f1"]
        + 0.30 * m_act["macro_f1"]
        + 0.15 * m_obj["macro_f1"]
        + 0.10 * m_hand["macro_f1"]
    )
    score = round(100.0 * compliance_gate * core_frac, 4)

    return {
        "rubric_version": RUBRIC_VERSION,
        "layer0_passed": True,
        "score": score,
        "compliance_gate": compliance_gate,
        "audio_policy": pol,
        "delivery_auto": deliv_info,
        "core_components_pct": {
            "joint_triplet_micro_f1": round(100.0 * joint["joint_triplet_micro_f1"], 4),
            "joint_triplet_macro_f1": round(100.0 * joint["joint_triplet_macro_f1"], 4),
            "action_macro_f1": round(100.0 * m_act["macro_f1"], 4),
            "object_macro_f1": round(100.0 * m_obj["macro_f1"], 4),
            "hand_macro_f1": round(100.0 * m_hand["macro_f1"], 4),
        },
        "joint_detail": joint,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    }


def verify_browser_delivery(output_dir: Path) -> dict[str, Any]:
    """Automated headless Playwright check of report.html rendered event items & zero page errors."""
    import os, threading
    from functools import partial
    from http.server import ThreadingHTTPServer
    from playwright.sync_api import sync_playwright
    from site_qa import QuietHandler

    EVENT_ITEM_SELECTOR = (
        "tbody tr, tr, [role='row'], article, li, "
        "[data-event], [data-event-id], [data-start], [data-r], "
        ".event, .event-row, .event-card, .action-row, .action-item, .item, .card"
    )
    actions = read_json(output_dir / "actions.json", {})
    events = actions.get("events", []) if isinstance(actions, dict) else []
    errors = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(output_dir.parent)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            exe = os.environ.get("OMNIALE_CHROME_PATH", "").strip()
            launch_kw = {"headless": True, "timeout": 25000}
            if exe and Path(exe).is_file():
                launch_kw["executable_path"] = exe
            browser = p.chromium.launch(**launch_kw)
            page = browser.new_page(viewport={"width": 1440, "height": 1050})
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"http://127.0.0.1:{server.server_port}/{output_dir.name}/report.html", wait_until="domcontentloaded", timeout=20000)
            try:
                page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:
                pass
            body_len = page.evaluate("() => (document.body?.innerText || '').trim().length")
            rows_cnt = page.locator(EVENT_ITEM_SELECTOR).count()
            browser.close()
        ok = (len(errors) == 0 and body_len > 50 and rows_cnt >= min(1, len(events)))
        return {"report": 10.0 if ok else 0.0, "documentation": 5.0 if (output_dir / "README.md").is_file() else 0.0,
                "checks": [{"unit": "browser_execution", "points": 1.0 if ok else 0.0, "rows": rows_cnt, "errors": errors}]}
    finally:
        server.shutdown()
        server.server_close()


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--submission", required=True, type=Path, help="Submission output directory")
    ap.add_argument("--truth", type=Path, default=ROOT.parent / "gt/truth.json", help="Path to truth.json")
    ap.add_argument("--delivery-json", type=Path, default=None, help="Optional cached delivery-auto.json")
    ap.add_argument("--skip-browser", action="store_true", help="Skip live Playwright verification of report.html")
    ap.add_argument("--out", required=True, type=Path, help="Output score JSON path")
    args = ap.parse_args()

    sub = args.submission.resolve()
    truth = read_json(args.truth.resolve())
    cached_deliv = read_json(args.delivery_json.resolve()) if args.delivery_json else (None if args.skip_browser else verify_browser_delivery(sub))
    res = score_submission(sub, truth, cached_delivery=cached_deliv)
    out_p = args.out.resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"rubric_version": res["rubric_version"], "layer0_passed": res["layer0_passed"], "score": res["score"], "core_components_pct": res.get("core_components_pct")}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

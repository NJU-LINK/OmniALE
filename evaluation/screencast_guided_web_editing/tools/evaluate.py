#!/usr/bin/env python3
"""End-to-End Evaluator for screencast_guided_web_editing (22/22 deterministic Playwright assertions + No-Damage gate)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from playwright.sync_api import sync_playwright

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import evaluate_omni2web_det as edet  # noqa: E402
import evaluate_omni2web_v5 as ev5  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--edited-html", required=True, type=Path, help="Submitted output/edited.html")
    ap.add_argument("--source-html", required=True, type=Path, help="Staged input/source.html")
    ap.add_argument("--no-damage-factor", type=float, default=1.0, help="Pre-audited collateral no-damage multiplier in [0, 1]")
    ap.add_argument("--out", required=True, type=Path, help="Evaluation output dir")
    args = ap.parse_args()

    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    src_html = args.source_html.resolve()
    cand_html = args.edited_html.resolve()

    with sync_playwright() as p:
        exe = os.environ.get("OMNIALE_CHROME_PATH", "").strip()
        kw = {"headless": True}
        if exe and Path(exe).is_file():
            kw["executable_path"] = exe
        browser = p.chromium.launch(**kw)
        pg_src = browser.new_page(viewport=ev5.VIEWPORT)
        pg_src.goto(src_html.as_uri(), wait_until="domcontentloaded")
        s_src = ev5.snap_118_v5(pg_src)
        pg_src.close()

        errs = []
        pg_cand = browser.new_page(viewport=ev5.VIEWPORT)
        pg_cand.on("pageerror", lambda e: errs.append(str(e)))
        pg_cand.goto(cand_html.as_uri(), wait_until="domcontentloaded")
        s_cand = ev5.snap_118_v5(pg_cand)
        pg_cand.close()
        browser.close()

    l0_ok = s_cand["bodyLen"] > 100 and len(errs) == 0
    items = ev5.eval_118_items_v5(s_src, s_cand)
    metrics = edet.compute_score(items, float(args.no_damage_factor), l0_ok)
    res = {
        "rubric_version": "omni2web-118-det-v5",
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "no_damage_factor": float(args.no_damage_factor),
        "layer0_passed": l0_ok,
        "page_errors": errs,
        **metrics,
        "items": items,
    }
    (out_dir / "result_det_v5.json").write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"rubric_version": res["rubric_version"], "layer0_passed": l0_ok, "items_met": res["items_met"], "score": res["score"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

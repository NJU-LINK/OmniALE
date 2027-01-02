#!/usr/bin/env python3
"""End-to-End Evaluator for uptown_funk_music_video_qc (music2mv-v10.2-hungarian-bin-rp-gemini4)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
EVAL_DIR = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import grade_split_v10_2_gemini4 as g102  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--review", required=True, type=Path, help="Path to submitted output/review.json")
    ap.add_argument("--gt-dir", type=Path, default=EVAL_DIR / "gt", help="Directory containing gold.json")
    ap.add_argument("--out", required=True, type=Path, help="Evaluation output directory")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    review = json.loads(args.review.resolve().read_text(encoding="utf-8-sig"))
    res = g102.evaluate_packet("mv_uptown", args.gt_dir.resolve(), review, args.out.resolve(), force=args.force)
    print(json.dumps({
        "rubric_version": res["rubric_version"],
        "layer0_passed": res["layer0_passed"],
        "score": res["score"],
        "r_bin_pct": res.get("r_bin_pct"),
        "p_bin_pct": res.get("p_bin_pct"),
        "matched_count": res.get("matched_count"),
        "gold_count": res.get("gold_count"),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""End-to-End Evaluator for regional_folktale_localization (dialect-v3.1-av-gated-semantic-gemini4)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
EVAL_DIR = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import grade_v3 as gv3  # noqa: E402
import grade_v3_1 as gv31  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--submission", required=True, type=Path, help="Submission output dir (repaired_subtitled.mkv, zh-CN.ass, segments.json, qc_report.json)")
    ap.add_argument("--rough-video", required=True, type=Path, help="Staged task input/rough_cut.mp4")
    ap.add_argument("--clean-audio", type=Path, default=EVAL_DIR / "gt/clean_master.wav", help="GT clean_master.wav")
    ap.add_argument("--truth", type=Path, default=EVAL_DIR / "gt/truth_v4.json", help="GT truth_v4.json")
    ap.add_argument("--out", required=True, type=Path, help="Evaluation output dir")
    ap.add_argument("--mock-semantic", choices=["oracle", "empty"], default=None)
    args = ap.parse_args()

    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    raw = gv3.grade(
        args.truth.resolve(), args.clean_audio.resolve(), args.rough_video.resolve(),
        args.submission.resolve(), out_dir / "result_v3.json",
        mock_semantic=args.mock_semantic, judge_model="gemini-helium", judge_effort="HIGH",
    )
    final = gv31.rescore_result(raw)
    final["rubric_version"] = "dialect-v3.1-av-gated-semantic-gemini4"
    final["judge"] = {"model": "gemini-helium", "thinkingLevel": "HIGH"}
    (out_dir / "result_v3_1_gemini4.json").write_text(json.dumps(final, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "rubric_version": final["rubric_version"],
        "hard_gate_ok": final["hard_gate_ok"],
        "score": final["score"],
        "semantic_pct": final["semantic_pct"],
        "av_gate": final["av_gate"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

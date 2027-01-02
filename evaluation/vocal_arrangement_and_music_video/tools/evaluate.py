#!/usr/bin/env python3
"""End-to-End Evaluator for vocal_arrangement_and_music_video (code2av-v3-natural80-gemini4-bin16)."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
EVAL_DIR = TOOLS_DIR.parent
for p in (TOOLS_DIR, EVAL_DIR.parent / "common"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import regrade_v3_gemini4 as v3g4  # noqa: E402


def _make_transport_mp4(mv_mp4: Path, out_mp4: Path) -> Path:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    if not out_mp4.is_file():
        subprocess.run([
            "ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(mv_mp4),
            "-vf", "fps=2,scale=640:-2", "-c:v", "libx264", "-preset", "fast", "-crf", "26",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", str(out_mp4),
        ], check=True)
    return out_mp4


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--submission", required=True, type=Path, help="Submission output directory containing mv.mp4")
    ap.add_argument("--out", required=True, type=Path, help="Evaluation output directory")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    import grade_case  # noqa: E402

    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    sub_dir = args.submission.resolve()

    obj_rep = grade_case.grade_submission(sub_dir, out_dir=out_dir, mode="objective-only")
    if not obj_rep.get("l1_passed"):
        res = {"rubric_version": v3g4.RUBRIC_VERSION, "l1_passed": False, "final_score": 0.0, "l1_gate": obj_rep["l1_gate"]}
        (out_dir / "RESULT_v3_gemini4.json").write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"l1_passed": False, "final_score": 0.0}))
        return

    _make_transport_mp4(sub_dir / "mv.mp4", out_dir / "holistic_judge_r1/transport_judge.mp4")
    res = v3g4.regrade_target(sub_dir.name, out_dir / "RESULT.json", round_no=1, force=args.force)
    print(json.dumps({
        "rubric_version": res["rubric_version"],
        "l1_passed": res["l1_passed"],
        "objective_score_80": res["objective_score_80"],
        "axis5_score_20": res["axis5_score_20"],
        "axis5_passed_count": res["axis5_passed_count"],
        "final_score": res["final_score"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

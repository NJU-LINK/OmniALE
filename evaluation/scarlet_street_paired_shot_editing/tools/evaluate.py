#!/usr/bin/env python3
"""End-to-End Evaluator for scarlet_street_paired_shot_editing (commentary-v3-obj80-bin20-dualiou-gemini4).

Runs Stage 1 (deterministic completeness C, verification V, pure-IoU localization, 55s/42s window slicing +
Gemini Helium 3-in-1 checks) and Stage 2 (Gemini Helium B01..B10 atomic production checks + final score).
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
EVAL_DIR = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import eval_v15_scarlet_ncp_v2 as stage1_mod  # noqa: E402
import eval_commentary_v3_gemini4 as v3g4  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--submission", required=True, type=Path, help="Submission output directory")
    ap.add_argument("--source-video", required=True, type=Path, help="Task input source.mp4")
    ap.add_argument("--ref", type=Path, default=EVAL_DIR / "gt/reference.json", help="Path to reference.json")
    ap.add_argument("--out", required=True, type=Path, help="Fresh evaluation output directory")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    out_dir = args.out.resolve()
    ref_path = args.ref.resolve()
    src_mp4 = args.source_video.resolve()
    assert ref_path.is_file(), f"Missing reference.json: {ref_path}"
    assert src_mp4.is_file(), f"Missing source.mp4: {src_mp4}"

    # Stage a temporary version tree matching expected relative layout without needing legacy freeze hashes
    stage_root = out_dir / "_stage_env"
    v_dir = stage_root / "v15_scarlet_street_ncp_v2"
    (v_dir / "evaluator").mkdir(parents=True, exist_ok=True)
    (v_dir / "task/input").mkdir(parents=True, exist_ok=True)
    shutil.copy2(ref_path, v_dir / "evaluator/reference.json")
    if not (v_dir / "task/input/source.mp4").exists():
        try:
            (v_dir / "task/input/source.mp4").symlink_to(src_mp4)
        except OSError:
            shutil.copy2(src_mp4, v_dir / "task/input/source.mp4")
    from scheme_c_eval_lib import sha256
    freeze_stub = {"evaluation_hashes": {}, "input_hashes": {"input/source.mp4": sha256(src_mp4)}}
    (v_dir / "freeze.json").write_text(json.dumps(freeze_stub), encoding="utf-8")

    stage1_mod.ROOT = stage_root
    if hasattr(stage1_mod, "v14"):
        stage1_mod.v14.ROOT = stage_root
    run_out = out_dir / "stage1"
    s1 = stage1_mod.run_grade("v15_scarlet_street_ncp_v2", args.submission.resolve(), run_out, workers=args.workers, prep_only=True)
    if float(s1.get("completeness_C", 0.0)) == 0.0:
        (out_dir / "score-v3-gemini4.json").write_text(json.dumps(s1, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"score": 0.0, "completeness_C": 0.0}, ensure_ascii=False))
        return

    res = v3g4.evaluate_run(run_out, force=args.force)
    (out_dir / "score-v3-gemini4.json").write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "rubric_version": res["rubric_version"],
        "score": res["score"],
        "components": res["components"],
        "strict_3in1_segments_passed": res["strict_3in1_segments_passed"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

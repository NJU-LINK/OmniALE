#!/usr/bin/env python3
"""Unified 5-Axis Grader for code2av_vocal_mv/v1 (100.00 pts)."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from check_delivery import evaluate_delivery
from eval_arrangement_aesthetics import evaluate_arrangement_and_aesthetics
from eval_harmony_rhythm import evaluate_harmony_and_rhythm
from eval_mixing import evaluate_mixing
from eval_video_avsync import evaluate_video_and_avsync


def grade_submission(
    submission_dir: Path,
    out_dir: Path | None = None,
    mode: str = "objective-only",
    allow_reference_oracle: bool = False,
) -> dict[str, Any]:
    if mode != "objective-only":
        raise ValueError("Use evaluate.py for complete scoring")
    sub = submission_dir.resolve()
    l1 = evaluate_delivery(sub, allow_reference_oracle=allow_reference_oracle)

    if not l1["l1_passed"]:
        report: dict[str, Any] = {
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
            "submission_dir": str(sub),
            "mode": mode,
            "l1_passed": False,
            "forbidden_media_detected": l1["forbidden_media_detected"],
            "raw_score": 0.0,
            "final_score": 0.0,
            "scores": {
                "axis1_harmony_rhythm": 0.0,
                "axis2_arrangement_aesthetics": 0.0,
                "axis3_mixing": 0.0,
                "axis4_video_avsync": 0.0,
                "axis5_holistic_av_judge": None,
            },
            "l1_gate": l1,
        }
    else:
        ax1 = evaluate_harmony_and_rhythm(sub)
        harmony_compat = ax1["a11_key_scale"]["score"] + ax1["a12a_consonance"]["score"]
        ax2 = evaluate_arrangement_and_aesthetics(sub, harmony_compat_pts=harmony_compat)
        ax3 = evaluate_mixing(sub)
        ax4 = evaluate_video_and_avsync(sub)

        obj_total = round(
            ax1["axis1_score"] + ax2["axis2_score"] + ax3["axis3_score"] + ax4["axis4_score"],
            4,
        )

        ax5 = None
        final_score = obj_total

        report = {
            "evaluated_at": datetime.now(timezone.utc).isoformat(),
            "submission_dir": str(sub),
            "mode": mode,
            "l1_passed": True,
            "forbidden_media_detected": l1["forbidden_media_detected"],
            "objective_score_80": obj_total,
            "raw_score": final_score,
            "final_score": final_score,
            "scores": {
                "axis1_harmony_rhythm": ax1["axis1_score"],
                "axis2_arrangement_aesthetics": ax2["axis2_score"],
                "axis3_mixing": ax3["axis3_score"],
                "axis4_video_avsync": ax4["axis4_score"],
                "axis5_holistic_av_judge": ax5["axis5_score"] if ax5 is not None else None,
            },
            "l1_gate": l1,
            "axis1": ax1,
            "axis2": ax2,
            "axis3": ax3,
            "axis4": ax4,
            "axis5": ax5,
        }

    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "RESULT.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    return report

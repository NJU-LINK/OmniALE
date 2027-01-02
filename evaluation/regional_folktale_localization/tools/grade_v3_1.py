#!/usr/bin/env python3
"""Dialect Subtitles v3.1 Grader: AV-Gated Semantic Scoring.

Applies a multiplicative audiovisual compliance gate on top of 24-shot semantic
accuracy while preserving strict Layer 0 media/subtitle hard gates:
  AV_repair_frac = axis2_av_repair / 30.0
  Vis_ass_frac   = (axis1_visual_ass + axis4_packaging) / 20.0
  Sem_frac       = axis3_semantic / 50.0
  AV_gate        = 0.15 + 0.85 * (AV_repair_frac ** 0.7) * (Vis_ass_frac ** 0.5)
  Score          = 100.0 * Sem_frac * AV_gate  (0.0 if hard_gate_ok is False)
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUBRIC_VERSION = "dialect-v3.1-av-gated-semantic"


def rescore_result(raw: dict) -> dict:
    hard_ok = bool(raw.get("hard_gate_ok", False))
    ax = raw.get("axes", {})
    a1 = float(ax.get("axis1_visual_ass", 0.0))
    a2 = float(ax.get("axis2_av_repair", 0.0))
    a3 = float(ax.get("axis3_semantic", 0.0))
    a4 = float(ax.get("axis4_packaging", 0.0))

    sem_frac = max(0.0, min(1.0, a3 / 50.0))
    av_repair_frac = max(0.0, min(1.0, a2 / 30.0))
    vis_ass_frac = max(0.0, min(1.0, (a1 + a4) / 20.0))
    av_gate = 0.15 + 0.85 * (av_repair_frac ** 0.7) * (vis_ass_frac ** 0.5)

    score = round(100.0 * sem_frac * av_gate, 2) if hard_ok else 0.0
    return {
        "material_version": raw.get("material_version"),
        "rubric_version": RUBRIC_VERSION,
        "formula": "hard_gate * 100 * Sem_frac * (0.15 + 0.85 * (AV_repair_frac^0.7) * (Vis_ass_frac^0.5))",
        "score": score,
        "hard_gate_ok": hard_ok,
        "semantic_pct": round(100.0 * sem_frac, 4),
        "av_repair_pct": round(100.0 * av_repair_frac, 4),
        "vis_ass_pct": round(100.0 * vis_ass_frac, 4),
        "av_gate": round(av_gate, 6),
        "prior_axes": ax,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    }


def main() -> None:
    raise SystemExit("Use evaluation/regional_folktale_localization/tools/evaluate.py to score a submission.")


if __name__ == "__main__":
    main()

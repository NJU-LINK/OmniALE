#!/usr/bin/env python3
"""RoomSound v5 Scorer: Multiplicative Engineering Compliance + Transient Spatial SELD Primary Score.

1. Uses the 48-pt browser/UI implementation check as a multiplicative engineering gate:
   Impl_Gate = impl_score / 48.0 (0.0 if broken).
2. Computes 4-class TRANSIENT temporal macro-F1 (bell, clapping, laughter, speech) rather than
   averaging in continuous 60-second background beds ('domestic' & 'music').
3. Weights (95% Spatial SELD + 5% Evidence Judge, gated by Impl_Gate):
     15% transient_temporal_macro_f1
     25% joint_location_f1@25deg
     15% episode_coverage_f1
     20% performer_idf1
     20% review_semantics (10 evidence-anchored directional/causal SELD queries)
      5% evidence_judge (4 binary criteria)
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS_DIR = ROOT / "results"
RUBRIC_VERSION = "roomsound-v5-seld-primary"
TRANSIENT_CLASSES = ("bell", "clapping", "laughter", "speech")

WEIGHTS = {
    "transient_temporal_macro_f1": 15.0,
    "joint_location_f1": 25.0,
    "episode_coverage_f1": 15.0,
    "performer_idf1": 20.0,
    "review_semantics": 20.0,
    "evidence_judge": 5.0,
}
assert abs(sum(WEIGHTS.values()) - 100.0) < 1e-9


def score_from_result(r3: dict) -> dict:
    impl = r3.get("implementation", {})
    impl_score = float(impl.get("score", 0.0))
    impl_max = float(impl.get("maximum", 48.0)) or 48.0
    impl_frac = max(0.0, min(1.0, impl_score / impl_max))
    layer0_ok = impl_frac >= 0.50

    if not layer0_ok:
        return {
            "rubric_version": RUBRIC_VERSION,
            "layer0_passed": False,
            "score": 0.0,
        }

    base = r3["perception"]["base"]
    per_cls = base["temporal"]["per_class"]
    transient_f1 = sum(float(per_cls[c]["f1"]) for c in TRANSIENT_CLASSES) / len(TRANSIENT_CLASSES)
    jl_f1 = float(base["joint_location"]["f1"])
    ep_f1 = float(base["episode_coverage"]["f1"])
    idf1 = float(r3["perception"]["identity"]["idf1"])
    rev_sem = float(r3["perception"]["review_semantics"]["fraction"])

    ej = r3.get("evidence_judge", {})
    ej_max = float(ej.get("maximum", 2.0)) or 2.0
    ej_frac = max(0.0, min(1.0, float(ej.get("score", 0.0)) / ej_max))

    comps = {
        "transient_temporal_macro_f1": round(WEIGHTS["transient_temporal_macro_f1"] * transient_f1, 4),
        "joint_location_f1": round(WEIGHTS["joint_location_f1"] * jl_f1, 4),
        "episode_coverage_f1": round(WEIGHTS["episode_coverage_f1"] * ep_f1, 4),
        "performer_idf1": round(WEIGHTS["performer_idf1"] * idf1, 4),
        "review_semantics": round(WEIGHTS["review_semantics"] * rev_sem, 4),
        "evidence_judge": round(WEIGHTS["evidence_judge"] * ej_frac, 4),
    }
    raw_seld = sum(comps.values())
    final_score = round(impl_frac * raw_seld, 2)

    return {
        "rubric_version": RUBRIC_VERSION,
        "formula": "impl_gate * (15*transient_macro_f1 + 25*joint_loc_f1 + 15*episode_f1 + 20*idf1 + 20*review_sem + 5*evidence_judge)",
        "layer0_passed": True,
        "impl_gate": round(impl_frac, 6),
        "raw_seld_100": round(raw_seld, 4),
        "score": final_score,
        "transient_temporal_macro_f1": round(transient_f1, 6),
        "components": comps,
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    }


def main() -> None:
    # Calibration sanity check: synthetic Oracle (all 1.0) vs Broken player (impl=0) vs Random classifier
    oracle_r3 = {
        "score": 100.0,
        "implementation": {"score": 48.0, "maximum": 48.0},
        "perception": {
            "base": {
                "temporal": {"per_class": {c: {"f1": 1.0} for c in TRANSIENT_CLASSES}},
                "joint_location": {"f1": 1.0},
                "episode_coverage": {"f1": 1.0},
            },
            "identity": {"idf1": 1.0},
            "review_semantics": {"fraction": 1.0},
        },
        "evidence_judge": {"score": 2.0, "maximum": 2.0},
    }
    broken_r3 = {**oracle_r3, "implementation": {"score": 0.0, "maximum": 48.0}}
    assert score_from_result(oracle_r3)["score"] == 100.0
    assert score_from_result(broken_r3)["score"] == 0.0
    print("OK: RoomSound v5 synthetic self-check passed (oracle=100.0, broken=0.0)")


if __name__ == "__main__":
    main()

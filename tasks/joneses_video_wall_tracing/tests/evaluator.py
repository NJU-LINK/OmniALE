#!/usr/bin/env python3
"""Evaluate the two collected source ledgers and write a verifier receipt."""

import argparse
import json
from pathlib import Path
import tomllib

from score import HARD_GATE_FAILURE_SCORE, _submission, read_csv, score

CASE = Path(__file__).resolve().parents[1]
GROUND_TRUTH = CASE / "tests/ground_truth"


def evaluate(submission_dir):
    with (CASE / "task.toml").open("rb") as stream:
        task_id = tomllib.load(stream)["task_id"]
    kinds = ("video", "audio")
    paths = {kind: submission_dir / f"submission_{kind}.csv" for kind in kinds}
    submissions = {kind: _submission(paths[kind], kind) for kind in kinds}
    references = {
        kind: read_csv(GROUND_TRUTH / f"reference_{kind}.csv", kind, reference=True)
        for kind in kinds
    }
    details = score(submissions["video"][0], submissions["audio"][0],
                    references["video"], references["audio"])
    gates = {}
    for kind in kinds:
        _, error = submissions[kind]
        gates[f"{kind}_file_present"] = paths[kind].is_file()
        gates[f"{kind}_csv_readable_with_exact_header"] = error is None
        if error is not None:
            details[kind]["submission_error"] = error
    gates_passed = all(gates.values())
    if not gates_passed:
        # Preserve the per-ledger diagnostics in the receipt.
        details.update(score=float(HARD_GATE_FAILURE_SCORE), score_exact=str(HARD_GATE_FAILURE_SCORE))
    return {
        "task_id": task_id,
        "status": "scored" if all(gates.values()) else "hard_gate_failed",
        "score": details["score"],
        "hard_gates": gates,
        "metrics": {
            "video_score": details["video"]["score"],
            "audio_score": details["audio"]["score"],
        },
        "details": {key: value for key, value in details.items() if key not in {"score"}},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--submission", required=True, type=Path, help="Collected output directory.")
    parser.add_argument("--output", type=Path, default=Path("results/verifier/score.json"))
    args = parser.parse_args()
    try:
        result = evaluate(args.submission)
    except Exception as exc:
        result = {"task_id": CASE.name, "status": "evaluation_error", "score": None,
                  "error": f"{type(exc).__name__}: {exc}"}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return 2 if result["score"] is None else 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Score-only host adapter for the Mandarin lipreading variant."""
import argparse
import json
import math
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def archive_root(output):
    configured = os.environ.get("OMNIALE_LIPREADING_REVIEW_DIR")
    return Path(configured).absolute() if configured else output.parent / ".lipreading-variant"


def main():
    cli = argparse.ArgumentParser(allow_abbrev=False)
    cli.add_argument("submission", type=Path)
    cli.add_argument("--output", type=Path, default=Path("eval_result.json"))
    cli.add_argument("--evidence-review", type=Path, help="Replay this host archive's matching review.json only")
    cli.add_argument("--timeout", type=int, default=900)
    args = cli.parse_args()
    submission, output = args.submission.resolve(), args.output.resolve()
    if output.is_relative_to(submission):
        cli.error("Evaluation output must be outside the submission.")
    if not 1 <= args.timeout <= 900:
        cli.error("Timeout must be between 1 and 900 seconds.")
    output.parent.mkdir(parents=True, exist_ok=True)
    result = dict(task_id=ROOT.name, score=None, passed=None, pass_policy="not_defined_per_specification",
                  status="infrastructure_error", hard_gates=[], objective_metrics={}, judge_results=None)
    try:
        from evaluator_legacy import evaluate
        store = archive_root(output)
        if output.is_relative_to(store.resolve()):
            raise ValueError("Do not overwrite the judge archive")
        old = evaluate(submission, args.evidence_review, review_dir=store)
        if old["status"] == "invalid_submission":
            old.update(score=0.0, status="hard_gate_failed")
        elif old["status"] != "signed_reference_check":
            raise ValueError("Missing complete bound judge evidence")
        score = old["score"]
        if type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 100:
            raise ValueError("Invalid score")
        history = {k: old.pop(k) for k in ("passed", "formal_container_pass") if k in old}
        result.update(old, legacy_diagnostics=history)
    except Exception as exc:
        # Never copy provider payloads, credentials or private reference text into errors.
        message = str(exc) if type(exc) in (ValueError, RuntimeError) else type(exc).__name__
        result.update(error=message, status="infrastructure_error", score=None, passed=None)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                      encoding="utf-8")
    print(json.dumps({k: result.get(k) for k in ("task_id", "status", "score", "passed")}))


if __name__ == "__main__":
    main()
else:
    # Existing calibration scripts retain their imported scoring helpers.
    import runpy
    for key, value in runpy.run_path(str(ROOT / "tests/evaluator_legacy.py")).items():
        if not key.startswith("__"):
            globals().setdefault(key, value)

"""Deterministic formal admission entry for a frozen ground-truth task."""
import argparse
import hashlib
import json
import math
import os
import runpy
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MACHINE_REVIEW_CASES = {"01", "08", "10"}
NON_TERMINAL_STATUSES = {"held", "provisional_diagnostic_only", "not_run"}


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_frozen_truth(task_id):
    """Verify that the reviewed truth manifest is present and unchanged."""
    manifest_path = ROOT / "tests" / "GT_FREEZE.json"
    if not manifest_path.is_file():
        raise RuntimeError("Missing frozen ground-truth manifest")
    manifest = _read_json(manifest_path)
    if manifest.get("status") != "reviewed":
        raise RuntimeError("Frozen ground truth is not marked reviewed")
    if manifest.get("task_id") != task_id:
        raise RuntimeError("Frozen ground-truth task mismatch")
    freeze_id = manifest.get("freeze_id")
    if not isinstance(freeze_id, str) or not freeze_id.strip():
        raise RuntimeError("Frozen ground-truth freeze_id is missing")
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise RuntimeError("Frozen ground-truth file list is missing")
    root = ROOT.resolve()
    for entry in entries:
        if not isinstance(entry, dict):
            raise RuntimeError("Malformed frozen ground-truth file entry")
        relative = entry.get("path")
        if not isinstance(relative, str) or not relative:
            raise RuntimeError("Frozen ground-truth path is missing")
        path = (ROOT / relative).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise RuntimeError(f"Frozen ground-truth file is unavailable: {relative}")
        if path.stat().st_size != entry.get("bytes"):
            raise RuntimeError(f"Frozen ground-truth byte count mismatch: {relative}")
        if _sha256(path) != entry.get("sha256"):
            raise RuntimeError(f"Frozen ground-truth hash mismatch: {relative}")
    return freeze_id


def _candidate_failures(gates):
    if isinstance(gates, dict):
        return [dict(id=key, passed=False) for key, value in gates.items() if value is False]
    if isinstance(gates, list):
        return [gate for gate in gates if isinstance(gate, dict) and gate.get("passed") is False]
    return []


def _set_infrastructure_error(result, message):
    result.update(status="infrastructure_error", score=None, passed=None,
                  error=str(message)[:4000])
    return result


def _validate_machine_receipt(path, submission):
    if path is None:
        return
    resolved = path.resolve()
    if resolved.is_relative_to(submission.resolve()):
        raise ValueError("The machine review receipt must be outside the submitted files")
    if not resolved.is_file():
        raise OSError("Missing machine review receipt")
    receipt = _read_json(resolved)
    if not isinstance(receipt, dict):
        raise ValueError("Machine review receipt must be an object")
    if receipt.get("model") != "gemini-helium":
        raise ValueError("A pinned machine review receipt is required")
    if receipt.get("thinkingLevel") != "HIGH":
        raise ValueError("The machine review receipt must use HIGH thinking level")
    for key in ("actual_votes", "votes"):
        if type(receipt.get(key)) is not int or receipt[key] != 1:
            raise ValueError("Exactly one machine review is required")


def resolve_pending_review(result, submission, args, task_id, case):
    """Close a pending result without ever leaving it waiting for a person."""
    command = os.getenv("OMNIALE_JUDGE_COMMAND", "").strip()
    try:
        if case in MACHINE_REVIEW_CASES:
            if args.content_review is None and not command:
                raise RuntimeError("Missing machine review receipt or OMNIALE_JUDGE_COMMAND")
            _validate_machine_receipt(args.content_review, submission)
        freeze_id = validate_frozen_truth(task_id)
        adapter = ROOT / "tests" / "score_review.py"
        if not adapter.is_file():
            raise RuntimeError("Missing automatic scoring adapter")
        score_fn = runpy.run_path(str(adapter)).get("score")
        if not callable(score_fn):
            raise RuntimeError("Automatic scoring adapter has no score function")
        score_fn(ROOT, submission.resolve(), result, args.content_review, command,
                 os.getenv("OMNIALE_JUDGE_MODEL"))
        result["ground_truth_freeze_id"] = freeze_id
        if result.get("status") == "infrastructure_error":
            result["score"] = None
            return result
        if result.get("status") != "completed" or result.get("score") is None:
            raise RuntimeError("Automatic scoring did not produce a final score")
    except (OSError, ValueError, KeyError, TypeError, RuntimeError,
            subprocess.SubprocessError) as exc:
        _set_infrastructure_error(result, exc)
    return result


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("submission", type=Path)
    cli.add_argument("--output", type=Path, default=Path("eval_result.json"))
    cli.add_argument("--timeout", type=int, default=900)
    cli.add_argument("--content-review", type=Path)
    cli.add_argument("--preflight-only", action="store_true")
    args, extra = cli.parse_known_args()
    if args.output.resolve().is_relative_to(args.submission.resolve()):
        cli.error("Evaluation output must be outside the submission.")
    if not 1 <= args.timeout <= 900:
        cli.error("Timeout must be between 1 and 900 seconds.")
    meta = tomllib.loads((ROOT / "task.toml").read_text())
    task_id = meta["task_id"]
    result = dict(task_id=task_id, score=None, passed=None,
                  pass_policy="not_defined_per_specification",
                  status="infrastructure_error", hard_gates=[],
                  objective_metrics={}, judge_results=None)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="eval-", dir=args.output.parent) as folder:
        report = Path(folder) / "raw.json"
        try:
            run = subprocess.run(
                [sys.executable, str(ROOT / "tests/evaluator_legacy.py"),
                 str(args.submission.resolve()), "--output", str(report), *extra],
                capture_output=True, text=True, timeout=args.timeout,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": folder})
            if run.returncode or not report.is_file():
                result["error"] = (run.stderr or run.stdout or
                                   "Missing evaluator output")[-4000:]
            else:
                old = _read_json(report)
                result.update(old)
                history = {key: result.pop(key) for key in list(result)
                           if key in ("passed", "development_passed", "formal_pass",
                                      "formal_container_pass", "formal_eligible")}
                gates = old.get("hard_gates", old.get("hard_checks", old.get("checks", [])))
                result.update(task_id=task_id, passed=None,
                              pass_policy="not_defined_per_specification",
                              hard_gates=gates, legacy_diagnostics=history)
                failures = _candidate_failures(gates)
                failed = old.get("status") in ("hard_gate_failed", "invalid_submission", "invalid")
                failed = failed or bool(failures)
                host_error = (old.get("status") in ("evaluation_error", "infrastructure_error") or
                              bool(old.get("evaluation_errors")))
                if host_error:
                    result["candidate_gate_failures"] = failures
                    _set_infrastructure_error(result, "Host evaluation failed")
                elif failed:
                    result.update(score=0.0, status="hard_gate_failed", passed=False)
                elif result.get("status") == "pending_content_review":
                    case = str(_read_json(ROOT / "tests" / "legacy_rubric.json")
                               .get("case_number", "")).zfill(2)
                    if args.preflight_only and case in MACHINE_REVIEW_CASES:
                        result.update(score=None, passed=None, validation_only=True,
                                      formal_eligible=False,
                                      ground_truth_freeze_id=validate_frozen_truth(task_id))
                    else:
                        result = resolve_pending_review(result, args.submission, args,
                                                       task_id, case)
                status = result.get("status")
                if (isinstance(status, str) and
                    (status.startswith("pending") or status in NON_TERMINAL_STATUSES) and
                    not (args.preflight_only and status == "pending_content_review")):
                    _set_infrastructure_error(result, "Evaluation did not reach a terminal automatic result")
                if result.get("status") == "infrastructure_error":
                    result["score"] = None
                    result["passed"] = None
                score = result.get("score")
                if score is not None and (type(score) not in (int, float) or
                                          not math.isfinite(score) or not 0 <= score <= 100):
                    raise ValueError("Invalid score")
        except subprocess.TimeoutExpired:
            _set_infrastructure_error(result,
                                      "Evaluator timeout; do not record as a model zero.")
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
            _set_infrastructure_error(result, exc)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2,
                                      allow_nan=False) + "\n")
    print(json.dumps({key: result.get(key) for key in
                      ("task_id", "status", "score", "passed")}))


if __name__ == "__main__":
    main()
else:
    # Existing calibration scripts retain their imported scoring helpers.
    for key, value in runpy.run_path(str(ROOT / "tests/evaluator_legacy.py")).items():
        if not key.startswith("__"):
            globals().setdefault(key, value)
"""Batch scoring for cases 02, 03, 07, 09 and 18 on the evaluator host."""

import hashlib
import importlib
from contextlib import contextmanager
from functools import partial
import json
import math
import sys
import tempfile
import uuid
from pathlib import Path

import auto_score_evidence as evidence
import auto_score_measurements as measurements

TASKS = {
    "mandarin_dub_lip_sync_review": "02",
    "badminton_rally_analysis": "03",
    "brand_ident_animation": "07",
    "dual_mix_mandarin_dubbing": "09",
    "swedish_film_localization": "18",
}
MODEL = "gemini-helium"
POLICY = "omniale-auto-v1"
THINKING = "HIGH"

# These statuses mean that a machine evaluation did not produce a usable
# verdict. They are normalized at the shared boundary so callers never turn a
# missing service or receipt into a model score of zero. Task-local historical
# fixtures may still contain these strings.
UNAVAILABLE_STATUSES = frozenset({
    "pending_content_review",
    "pending_judge",
    "pending_isolated_replay",
    "pending_semantic_judgments",
    "pending_score",
    "held",
    "provisional_diagnostic_only",
    "not_run",
    "unscorable",
})


class MachineReviewUnavailable(RuntimeError):
    """The machine review path did not produce a complete automatic verdict."""


def infrastructure_result(task_id, error, *, retryable=True, scoring_policy=POLICY,
                           source_status=None):
    result = {
        "task_id": task_id,
        "score": None,
        "passed": None,
        "status": "infrastructure_error",
        "retryable": retryable,
        "scoring_policy": scoring_policy,
        "error": str(error),
    }
    if source_status is not None:
        result["source_status"] = source_status
    return result


def normalize_result(result, *, task_id=None, scoring_policy=POLICY):
    """Normalize evaluator output at the shared host boundary.

    A pending or otherwise unavailable machine path is an infrastructure
    failure with no score. Explicit hard-gate failures remain scoreable at 0
    because they describe a verified submission failure, not a missing judge.
    """
    if not isinstance(result, dict):
        return infrastructure_result(task_id or "unknown",
                                     "Evaluator report must be a JSON object",
                                     scoring_policy=scoring_policy)
    normalized = dict(result)
    if task_id is not None:
        normalized.setdefault("task_id", task_id)
    normalized.setdefault("scoring_policy", scoring_policy)
    status = normalized.get("status")
    pending = isinstance(status, str) and status.startswith("pending")
    if pending or status in UNAVAILABLE_STATUSES:
        source = status or "missing_status"
        normalized = infrastructure_result(
            normalized.get("task_id", task_id or "unknown"),
            normalized.get("error") or
            f"Automatic evaluation unavailable before completion (source status: {source})",
            retryable=True,
            scoring_policy=normalized.get("scoring_policy", scoring_policy),
            source_status=source,
        )
    elif normalized.get("evaluation_errors") or status in ("evaluation_error", "infrastructure_error"):
        normalized["status"] = "infrastructure_error"
        normalized["score"] = None
        normalized["passed"] = None
        normalized.setdefault("retryable", True)
    if normalized.get("status") == "infrastructure_error":
        normalized["score"] = None
        normalized["passed"] = None
        normalized.setdefault("retryable", True)
    return normalized


def require_complete_observations(rows, *, context="machine review"):
    """Reject unresolved machine observations before any task scorer runs.

    The permissive `decisions` helper remains available for historical fixture
    tests. Formal shared scoring calls this guard after assembling every
    observation, so an unresolved item cannot be silently converted by a task
    scorer into a numerical result.
    """
    if not isinstance(rows, dict):
        raise MachineReviewUnavailable(f"{context} did not return an observation object")
    missing = sorted(key for key, row in rows.items()
                     if not isinstance(row, dict) or type(row.get("value")) is not bool)
    if missing:
        raise MachineReviewUnavailable(
            f"{context} has no complete machine verdict for: {', '.join(missing)}")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def snapshot(root):
    files = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError(f"Unsupported submission entry {path.relative_to(root)}")
        if path.is_file():
            files[path.relative_to(root).as_posix()] = digest(path)
    return files


def write(path, data):
    with tempfile.NamedTemporaryFile(
        dir=path.parent, encoding="utf-8", mode="w", delete=False
    ) as stream:
        tmp = Path(stream.name)
        try:
            json.dump(data, stream, ensure_ascii=False, allow_nan=False, indent=2)
            stream.write("\n")
        except BaseException:
            stream.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def decisions(rows, expected):
    if not isinstance(rows, dict) or set(rows) != set(expected):
        raise ValueError("Judge response has missing or unexpected item IDs")
    result = {}
    for key, row in rows.items():
        item = expected[key] if isinstance(expected, dict) else {}
        pending = (isinstance(row, dict) and "value" in row and row["value"] is None
                   and isinstance(item, dict) and item.get("allow_unresolved")
                   and item.get("score_group") in ("planned", "actual", "performance", "mix")
                   and "gate" not in item)
        if (not isinstance(row, dict) or (type(row.get("value")) is not bool and not pending)
                or not isinstance(row.get("evidence"), str) or not row["evidence"].strip()):
            raise ValueError(f"Invalid judge decision for {key}")
        result[key] = {"value": row["value"], "evidence": row["evidence"]}
    return result


def classify_initial(result):
    checks = result.get("hard_checks", [])
    if result.get("evaluation_errors") or result["status"] in ("evaluation_error", "infrastructure_error", "held"):
        raise RuntimeError(str(result.get("evaluation_errors") or result.get("message") or result["status"]))
    if result["status"] in ("hard_gate_failed", "invalid_submission") or any(
        check.get("passed") is False for check in checks
    ):
        return {**result, "status": "hard_gate_failed", "score": 0.0, "unresolved": []}
    return None


@contextmanager
def task_modules(tests):
    """Several tasks use the same module names with different scoring rules."""
    names = {path.stem for path in tests.glob("*.py")}
    saved = {name: sys.modules.pop(name) for name in names if name in sys.modules}
    sys.path.insert(0, str(tests))
    try:
        yield
    finally:
        sys.path.pop(0)
        for name in names:
            sys.modules.pop(name, None)
        sys.modules.update(saved)


def _certify_attempt(report, task, sub, out, receipts, submitted):
    """Bind a new host attempt. Only the outer package verifier can sign off."""
    if report.get("task_id") != task.name or snapshot(sub) != submitted:
        raise ValueError("Submission or task changed during formal scoring")
    report.update(validation_only=False, formal_eligible=False, actual_votes=0,
                  model=MODEL, thinkingLevel=THINKING, judge_policy="gemini-helium-single-v1",
                  judge_request_count=len(receipts))
    if report["status"] == "hard_gate_failed" and report.get("score") == 0:
        if receipts:
            raise ValueError("A technical rejection must precede content judging")
        return
    if (report["status"] != "completed" or report.get("unresolved") or report.get("evaluation_errors")
            or type(report.get("score")) not in (int, float) or not math.isfinite(report["score"])
            or not 0 <= report["score"] <= 100):
        raise ValueError("Incomplete benchmark review")
    path = out / "content_review.json"
    review = read(path)
    binding = review["binding"]
    if (binding["task_id"] != task.name or binding["submission"] != submitted
            or binding["validation_only"] is not False or binding["model"] != MODEL
            or binding["thinking"] != THINKING or binding["votes"] != 1):
        raise ValueError("Unbound formal evidence")
    if task.name == "badminton_rally_analysis":
        stats = report["sampled_judge"]
        if stats["reused_batches"] or stats["requests"] != len(receipts):
            raise ValueError("Missing fresh sports review batches")
        if not receipts and (stats["audio_groups"] or stats["vlm_decisions"]):
            raise ValueError("Missing sports judge receipts")
    else:
        if not receipts:
            raise ValueError("No fresh judge receipts")
        expected = read(task / "tests/judge_prompts/checklist.json")["items"]
        if set(review["binary_observations"]) != {i["id"] for i in expected if not i.get("reference_excluded")}:
            raise ValueError("Missing content review items")
        require_complete_observations(review["binary_observations"])
        if task.name.startswith(('dual_mix_mandarin_dubbing', 'swedish_film_localization')) and len(review["judge_batches"]) != len(receipts):
            raise ValueError("Missing fresh dubbing review batches")
    receipts.sort(key=lambda row: row["request_sha256"])
    if len({r["request_sha256"] for r in receipts}) != len(receipts):
        raise ValueError("Duplicate judge vote")
    review["judge_receipts"] = receipts
    review["validation_only"] = False
    write(path, review)
    report.update(actual_votes=int(bool(receipts)), receipt_sha256=digest(path),
                  evidence_sha256=hashlib.sha256(json.dumps(receipts, sort_keys=True).encode()).hexdigest())


def run(repo, task, sub, out, *, judge=None, benchmark=False):
    case = TASKS[task.name]
    report = {"task_id": task.name, "score": None, "passed": None, "scoring_policy": POLICY}
    out.mkdir(parents=True, exist_ok=True)
    if benchmark:
        if (judge is not None or out.is_symlink() or any(out.iterdir()) or not sub.is_dir()
                or sub.is_symlink() or out.resolve().is_relative_to(sub.resolve())):
            return infrastructure_result(task.name, "Expected sealed input, fresh host directory and native judge")
        submitted = snapshot(sub)
        receipts = []
        # Dubbing stages each receipt until the role/batch validator accepts it.
        judge = evidence.request if case in ("09", "18") else partial(evidence.request, receipts=receipts)
    if case in ("09", "18"):
        report.update(stage="dubbing_preflight", automatic_path="dub16-auto-v3", judge_batches=[])
    if case == "03":
        report["scoring_policy"] = "sports-sampled-av-v3"
    if case == "07":
        report["scoring_policy"] = "code2video-v3"
        report["evidence_dir"] = "evidence-" + uuid.uuid4().hex
        (out / report["evidence_dir"]).mkdir(mode=0o700)
    (out / "content_review.json").unlink(missing_ok=True)
    try:
        with task_modules(task / "tests"):
            preflight = importlib.import_module("host_preflight")
            if case in ("09", "18"):
                preflight.check_environment(task, require_docker=True)
            else:
                preflight.check_environment(task)
            if not benchmark:  # The outer benchmark runner already checks the complete package.
                for asset in read(task / "environment/support/materials.lock.json")["files"]:
                    if digest(task / asset["package_path"]) != asset["sha256"]:
                        raise ValueError("Organizer material differs from lock: " + asset["path"])
            scorer = importlib.import_module("evaluator_legacy")
            initial = scorer.evaluate(sub) if case == "02" else scorer.inspect(sub)
            rejected = classify_initial(initial)
            if rejected is not None:
                report.update(rejected)
            else:
                report = score_submission(repo, task, sub, out, case, report, scorer, initial, judge,
                                          benchmark=benchmark, receipts=receipts if benchmark else None)
    except MachineReviewUnavailable as exc:
        report = infrastructure_result(
            task.name, str(exc), retryable=True,
            scoring_policy=report.get("scoring_policy", POLICY),
            source_status="machine_review_incomplete")
    except measurements.DeliveryFailure as exc:
        report.update(status="hard_gate_failed", score=0.0, error=str(exc))
    except measurements.MediaMeasurementError as exc:
        report.update(status="infrastructure_error", score=None, retryable=True,
                      error=str(exc), measurement_error=exc.details)
    except Exception as exc:
        report.update(status="infrastructure_error", score=None, retryable=True,
                      error=f"{type(exc).__name__}: {exc}")
    report = normalize_result(
        report, task_id=task.name,
        scoring_policy=report.get("scoring_policy", POLICY))
    report["passed"] = None
    report["pass_policy"] = "not_defined_per_specification"
    report["formal_eligible"] = False
    report["validation_only"] = True
    if benchmark and report["status"] != "infrastructure_error":
        try:
            _certify_attempt(report, task, sub, out, receipts, submitted)
        except Exception as exc:
            report = dict(infrastructure_result(task.name, str(exc)), formal_eligible=False, validation_only=True)
    try:
        write(out / "eval_result.json", report)
    except (TypeError, ValueError):
        report = {"task_id": task.name, "scoring_policy": POLICY, "status": "infrastructure_error",
                  "score": None, "passed": None, "retryable": True,
                  "error": "Evaluator reported a non-JSON or non-finite value"}
        if case in ("09", "18"):
            report.update(formal_eligible=False, validation_only=True,
                          pass_policy="not_defined_per_specification")
        write(out / "eval_result.json", report)
    return report


def score_submission(repo, task, sub, out, case, report, scorer, initial, judge, *, benchmark=False, receipts=None):
    tests = task / "tests"
    checklist_path = tests / "judge_prompts/checklist.json"
    checklist = read(checklist_path)
    rubric_path = tests / "legacy_rubric.json"
    rubric = read(rubric_path)
    for rel, expected in rubric.get("scoring", {}).get("certification_inputs", {}).items():
        if digest(tests / rel) != expected:
            raise ValueError(f"Scoring asset differs from registered revision: {rel}")
    if case != "03":
        if (checklist.get("judge_model"), checklist.get("thinking_level"), checklist.get("votes")) != (
                MODEL, THINKING, 1):
            raise ValueError("Unexpected automatic review protocol")
        if not checklist["items"] or len({i["id"] for i in checklist["items"]}) != len(checklist["items"]):
            raise ValueError("Duplicate or empty checklist")
    submission = snapshot(sub)
    binding = {
        "task_id": task.name, "validation_only": not benchmark, "votes": 1,
        "judge_policy": "gemini-helium-single-v1",
        "submission": submission,
        "model": MODEL, "thinking": THINKING, "policy": POLICY,
        "scorer_sha256": digest(tests / "evaluator_legacy.py"),
        "rubric_sha256": digest(rubric_path), "checklist_sha256": digest(checklist_path),
        "materials_lock_sha256": digest(task / "environment/support/materials.lock.json"),
        "truth": snapshot(tests / "ground_truth"),
        "engine": {name: digest(Path(__file__).with_name(name)) for name in (
            "batch_auto_score.py", "auto_score_evidence.py", "auto_score_measurements.py"
        )},
    }
    if case in ("09", "18"):
        binding.update(judge_parameters={"temperature": 0, "max_output_tokens": 24576},
                       case_engine=rubric["scoring"]["certification_inputs"])
    archive = out / report.get("evidence_dir", ".")
    if case == "03":
        from sports_sampled import score
        binding["policy"] = report["scoring_policy"]
        binding["case_engine"] = {name: digest(tests / name) for name in (
            "sports_sampled.py", "sports_report.py", "sport_score.py", "audio_events.py", "host_preflight.py"
        )}
        binding["judge_parameters"] = {"temperature": 0, "max_output_tokens": 24576}
        stats = {"requests": 0, "reused_batches": 0, "vlm_decisions": 0}
        report["sampled_judge"] = stats
        write(out / "objective_eval_result.json", initial)
        final = score(task, sub, out, initial, binding, decide=judge or evidence.request,
                      write=write, stats=stats)
        if snapshot(sub) != submission:
            (out / "content_review.json").unlink(missing_ok=True)
            raise ValueError("Submission changed during evaluation")
        return {**report, **final, "review_source": "model_and_host_measurements"}
    if case == "07":
        binding["policy"] = report["scoring_policy"]
        binding["case_engine"] = {p.name: digest(p) for p in tests.glob("*.py")
                                  if not p.name.startswith("test_")}
        binding["attempt"] = str(out.resolve())
        write(archive / "binding.json", binding)
        write(archive / "initial.json", initial)
    write(out / "objective_eval_result.json", initial)
    with tempfile.TemporaryDirectory(prefix="auto-score-", dir=out) as directory:
        work = Path(directory)
        local = {}
        extras = {}
        if case == "07":
            local, pulse_control = measurements.animation(task, sub, initial, archive)
            write(archive / "measurements.json", local)
        if case in ("09", "18"):
            report["stage"] = "dubbing_measurements"
            local, extras["objective_measurements"] = measurements.dubbing(task, sub, work, initial, rubric)
            receipt = out / ("measurements-" + uuid.uuid4().hex + ".json")
            write(receipt, {"validation_only": not benchmark, "binding": binding, **extras})
            report["measurements_file"] = receipt.name
            voice = extras["objective_measurements"]["voice"]
            if "attribution_windows" in voice:
                report["stage"] = "dubbing_role_attribution"
                assignments = evidence.adjudicate_roles(
                    task, sub, work, out, voice, binding, judge or evidence.request,
                    report["judge_batches"], receipts=receipts
                )
                voice["role_attribution"] = assignments
                report["fidelity_midpoint_roles"] = [role for role, row in assignments.items()
                                                     if row["status"] == "midpoint"]
                voice["fidelity"] = measurements.complete_dub_fidelity(
                    task, sub, work, rubric["scoring"]["voice_fidelity"], assignments
                )
                write(receipt, {"validation_only": not benchmark, "binding": binding, **extras})
            binding["measurements_sha256"] = digest(receipt)
            report["stage"] = "dubbing_content_review"
        items = {
            item["id"]: item for item in checklist["items"]
            if not item.get("reference_excluded")
        }
        judge_items = {key: item for key, item in items.items() if key not in local}
        if any(item.get("executor") == "objective" or item.get("modality") == "measurements"
               for item in judge_items.values()):
            raise ValueError("Missing local measurement for an objective checklist item")
        answers, additional = evidence.collect(
            task, sub, work, out, case, judge_items, binding, decide=judge or evidence.request,
            pulse_control=pulse_control if case == "07" else None,
            archive=archive if case == "07" else None,
            **({"journal": report["judge_batches"], "receipts": receipts} if case in ("09", "18") else {})
        )
        if case in ("09", "18"):
            observations = evidence.dub_answers({**local, **answers}, items, case)
            require_complete_observations(observations, context=f"case {case} dubbing review")
            extras.update(judge_batches=report["judge_batches"], validation_only=not benchmark)
            report["stage"] = "dubbing_aggregation"
        else:
            observations = decisions({**local, **answers}, items)
            require_complete_observations(observations, context=f"case {case} machine review")
        if case == "07":
            metrics = initial["objective_metrics"]
            gap = metrics["objective_control_measurements"]["source_time_max_error"]
            if gap > 1/24 + 1e-7:
                observations["07-V_local-2-1"] = measurements.row(False, f"Maximum source error {gap:.6f}s")
            write(archive / "observations.json", observations)
        extras.update(additional)
        if snapshot(sub) != submission:
            raise ValueError("Submission changed during evaluation")
        final = finalize(scorer, sub, case, initial, observations, extras, work)
        if case in ("09", "18"):
            report["stage"] = "dubbing_complete"
        if case == "07":
            import shutil
            for name in ("strict-score.json", "R-frames.csv", "E-frames.csv"):
                if (work / name).exists():
                    shutil.copyfile(work / name, archive / name)
        if type(final.get("score")) not in (int, float) or not math.isfinite(final["score"]):
            raise ValueError("Scoring did not produce a finite total")
        if not 0 <= final["score"] <= 100:
            raise ValueError("Final score lies outside 0–100")
        write(out / "content_review.json", {
            "binding": binding, "binary_observations": observations, **extras,
            "review_source": "model_and_host_measurements",
        })
    return {**report, **final, "review_source": "model_and_host_measurements"}


def finalize(scorer, sub, case, initial, observations, extras, work):
    if case == "02":
        result = scorer.evaluate(sub, {
            "binary_observations": observations, "semantic_matches": extras["semantic_matches"]
        })
        if result.get("status") != "completed":
            raise ValueError(result.get("message") or "Incomplete lipreading judge evidence")
        return result
    return scorer.score_automatic(sub, initial, observations, extras, work)


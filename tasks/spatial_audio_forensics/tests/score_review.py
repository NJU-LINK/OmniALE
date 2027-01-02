"""One machine review per sealed OmniEcho delivery. Never consume historical scores."""
import hashlib
import json
import math
from pathlib import Path
import runpy
import shlex
import subprocess

MODEL = "gemini-helium"
POLICY = "gemini-helium-single-v1"


def unique_fields(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError("Duplicate field in review JSON")
        data[key] = value
    return data


def parse_review(text):
    data = json.loads(text, object_pairs_hook=unique_fields)
    json.dumps(data, allow_nan=False)
    if not isinstance(data, dict):
        raise ValueError("Expected a machine review object")
    return data


def validation_scope(receipt):
    """Keep standalone lab and trusted host machine evidence distinct."""
    if not isinstance(receipt, dict) or receipt.get('formal_eligible') is not False:
        raise ValueError('Expected a machine observation, not a certified score')
    if (receipt.get('human_reviewed', False) is not False or receipt.get('reviewers')
            or any(key in receipt for key in ('score','total_score','component_scores'))):
        raise ValueError('Expected machine observations without precomputed scores')
    if receipt.get('validation_only') is True:
        if receipt.get('review_kind', 'machine_validation') != 'machine_validation':
            raise ValueError('Mismatched lab receipt')
        return True
    if (receipt.get('validation_only') is not False or receipt.get('status') != 'machine_benchmark'
            or receipt.get('review_kind') != 'machine_benchmark' or receipt.get('human_reviewed') is not False
            or receipt.get('scope') != 'benchmark_machine_review' or receipt.get('finishReason') != 'STOP'
            or receipt.get('modelVersion') != 'gemini-helium' or receipt.get('judge_policy') != 'gemini-helium-single-v1'
            or not isinstance(receipt.get('evidence_sha256'),str) or len(receipt['evidence_sha256']) != 64
            or any(c not in '0123456789abcdef' for c in receipt['evidence_sha256'])):
        raise ValueError('Invalid benchmark machine receipt')
    return False


def check_profile(review):
    validation_scope(review)
    if (not isinstance(review, dict) or review.get("model") != MODEL or review.get("thinkingLevel") != "HIGH"
            or review.get("judge_policy") != POLICY
            or any(type(review.get(k)) is not int or review[k] != 1
                   for k in ("votes", "actual_votes"))
            or review.get("formal_eligible") is not False
            or review.get("draft", False) is not False
            or review.get("reviewers", []) != []
            or review.get("finishReason", "STOP") != "STOP"
            or review.get("modelVersion", MODEL) != MODEL
            or type(review.get("temperature", 0)) not in (int, float)
            or review.get("temperature", 0) != 0
            or review.get("error") or review.get("evaluation_errors")
            or {"score", "total_score", "component_scores"} & review.keys()):
        raise ValueError("Expected a complete validation-only single Gemini HIGH receipt")


def invoke(command, request):
    argv = shlex.split(command)
    if not argv:
        raise ValueError("Empty judge command")
    try:
        proc = subprocess.run(argv, input=json.dumps(request, allow_nan=False),
                              capture_output=True, text=True, timeout=480, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        # Never include command arguments, credentials or gateway output in the report.
        raise ValueError("Judge command failed: " + type(exc).__name__) from None
    return parse_review(proc.stdout)


def read(path):
    return parse_review(path.read_text(encoding="utf-8-sig"))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def bindings(task, submission, checklist):
    files = {}
    for path in sorted(submission.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("Unexpected entry in sealed submission")
        if path.is_file():
            files[path.relative_to(submission).as_posix()] = digest(path)
    return dict(task_id=task.name, files=files, checklist_sha256=digest(checklist))


def load_checklist(task):
    path = task / "tests/judge_prompts/checklist.json"
    checklist = read(path)
    items = checklist["items"]
    if task.name == "multichannel_acoustic_evidence":
        sync = read(task / "SYNC_VERSION.json")
        if (sync["host_checklist_sha256"] != digest(path)
                or sync["host_checklist_size"] != len(items)):
            raise ValueError("Private S1081 checklist differs from SYNC_VERSION")
    if (not isinstance(items, list) or len(items) != 26
            or len({item["id"] for item in items}) != len(items)
            or type(checklist.get("votes")) is not int or checklist["votes"] != 1
            or checklist.get("judge_model") != MODEL
            or checklist.get("thinking_level", checklist.get("thinking")) != "HIGH"
            or checklist.get("temperature", 0) != 0):
        raise ValueError("Expected the frozen single-vote OmniEcho checklist")
    return checklist


def check_host(record, required, expected):
    if (not isinstance(record, dict) or record.get("bindings") != expected
            or not isinstance(record.get("observations"), dict)
            or set(record["observations"]) != required
            or record.get("error") or record.get("evaluation_errors")
            or record.get("status") in ("infrastructure_error", "evaluation_error")):
        raise ValueError("Missing, stale or incomplete browser/reproduction measurements")
    rows = {}
    for key, row in record["observations"].items():
        if (not isinstance(row, dict) or type(row.get("value")) is not bool
                or not isinstance(row.get("evidence"), str) or not row["evidence"].strip()):
            raise ValueError("Invalid host measurement for " + key)
        rows[key] = {"value": row["value"], "evidence": row["evidence"]}
    return rows


def external(path, submission):
    path = Path(path)
    if path.resolve().is_relative_to(submission.resolve()) or not path.is_file():
        raise ValueError("Expected a host record outside the submitted files")
    return read(path)


def measured_keys(checklist):
    required = {item["id"] for item in checklist["items"]
                if item.get("executor") == "objective" or item.get("score_group") == "browser"
                or item["id"].endswith("-process-reproducible")}
    if len(required) != 5:
        raise ValueError("Checklist has no host measurements")
    return required


def validate_receipt(task, submission, receipt, host=None):
    """Offline validation, also callable from the organizer's batch entry."""
    tests = task / "tests"
    checklist_path = tests / "judge_prompts/checklist.json"
    checklist = load_checklist(task)
    expected = bindings(task, submission, checklist_path)
    required = measured_keys(checklist)
    check_profile(receipt)
    if receipt.get("validation_only") and receipt.get("status", "completed") != "completed":
        raise ValueError("Incomplete judge response")
    if receipt.get("bindings") != expected:
        raise ValueError("Review does not bind this submission and checklist")
    observations = receipt.get("binary_observations")
    if (not isinstance(observations, dict)
            or set(observations) != {item["id"] for item in checklist["items"]}
            or any(not isinstance(row, dict) or set(row) != {"value", "evidence"}
                   for row in observations.values())):
        raise ValueError("Expected exactly one boolean and citation per item")
    measured = check_host(receipt.get("host_record"), required, expected)
    if (any(type(observations[key]["value"]) is not bool or observations[key] != row
            for key, row in measured.items())
            or (host is not None and measured != check_host(host, required, expected))):
        raise ValueError("Review and host measurements disagree")
    legacy = runpy.run_path(str(tests / "binary_review.py"))
    binary = legacy["aggregate"](checklist, observations)
    if not binary["complete"]:
        raise ValueError("Incomplete OmniEcho review")
    return binary


def validate_metrics(metrics):
    nav = metrics["evidence_validation"]["localized_navigation"]
    if (len(nav) != 17 or len({row["record_id"] for row in nav}) != 17
            or any(type(row["localized_navigation"]) is not bool for row in nav)
            or type(metrics["fact_accuracy"]) not in (float, int)
            or not 0 <= metrics["fact_accuracy"] <= 1):
        raise ValueError("Missing or invalid objective evidence")
    return nav


def apply_focus_limits(checklist, binary, metrics):
    """Limit grounding, not factual correctness. Preserve the raw judge observations."""
    excluded = set(metrics['unsupported_focus_atoms'])
    if not excluded:
        return binary
    support = {item['id']:item for item in checklist['items'] if item.get('score_group')=='grounding'}
    by_atom = {item['id'].removeprefix('06-support-'): item for item in support.values()}
    if len(by_atom) != 18 or not excluded <= by_atom.keys():
        raise ValueError('Unbound grounding criteria')
    group = binary['groups']['grounding']
    awarded = sum(item['weight'] for atom, item in by_atom.items()
                  if atom not in excluded and binary['answers'][item['id']]['value'])
    groups = {**binary['groups'], 'grounding': {**group, 'awarded': awarded}}
    return {**binary, 'groups': groups, 'excluded_grounding': sorted(by_atom[a]['id'] for a in excluded)}


def score(task, submission, result, receipt_path, command, pinned_model, host_path=None):
    tests = task / "tests"
    checklist_path = tests / "judge_prompts/checklist.json"
    checklist = load_checklist(task)
    expected = bindings(task, submission, checklist_path)
    metrics = result["objective_metrics"]
    nav = validate_metrics(metrics)
    required = measured_keys(checklist)
    host = external(host_path, submission) if host_path else None
    if host is not None:
        check_host(host, required, expected)
    if receipt_path is not None:
        receipt = external(receipt_path, submission)
    else:
        if pinned_model and pinned_model != MODEL:
            raise ValueError("Unexpected judge model")
        request = dict(bindings=expected, submission=str(submission), task_directory=str(task),
                       model=MODEL, thinkingLevel="HIGH", temperature=0, votes=1,
                       judge_policy=POLICY, objective_metrics=metrics, checklist=checklist)
        if host is not None:
            request["host_record"] = host
        if command:
            receipt = invoke(command, request)
        else:
            raise ValueError("Missing automatic judge command or machine receipt")
    if not isinstance(receipt, dict) or receipt.get("bindings") != expected:
        raise ValueError("Receipt does not match the initial submission")
    binary = validate_receipt(task, submission, receipt, host)
    binary = apply_focus_limits(checklist, binary, metrics)
    legacy = runpy.run_path(str(tests / "binary_review.py"))
    navigation = sum(x["localized_navigation"] for x in nav) / len(nav)
    verified = {}
    value = legacy["total_score"]("06", metrics, binary, {"navigation": navigation}, verified)
    if not math.isfinite(value) or not 0 <= value <= 100.000001:
        raise ValueError("Invalid reviewed score")
    metrics.update(verified, navigation=navigation)
    result.update(score=min(value, 100), status="completed", unresolved=[], judge_results=binary,
                  review_source="model_and_host_measurements", judge_policy=POLICY,
                  validation_only=receipt["validation_only"], formal_eligible=False, passed=None,
                  review_bindings=expected, model=MODEL, thinkingLevel="HIGH", actual_votes=1)

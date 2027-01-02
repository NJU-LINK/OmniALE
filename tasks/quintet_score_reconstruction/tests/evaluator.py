"""Stable host entry: preflight, unchanged task implementation, normalized result."""
import argparse
import json
import math
import os
import signal
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]


FINAL_STATUSES = {"evaluated", "hard_gate_failed", "infrastructure_error"}


def normalize(result):
    if not isinstance(result, dict):
        raise ValueError("Evaluator report must be an object")
    errors = result.get("evaluation_errors")
    status = result.get("status")
    if any(field in result for field in ("bounds", "score_bounds", "score_interval")):
        raise ValueError("Diagnostic ranges are not evaluation results")
    if errors or result.get("pending") or status in ("evaluation_error", "infrastructure_error"):
        result.update(status="infrastructure_error", score=None, passed=None)
        if "score_100" in result:
            result["score_100"] = None
    elif isinstance(status, str) and (status.startswith("pending") or status in
             ("held", "provisional_diagnostic_only", "not_run")):
        result.update(
            status="infrastructure_error",
            score=None,
            passed=None,
            error="Formal evaluator returned a retired pending state: " + status,
        )
        if "score_100" in result:
            result["score_100"] = None
    elif status not in FINAL_STATUSES:
        raise ValueError("Formal evaluator returned an unsupported status: " + str(status))
    value = result.get("score")
    if result["status"] != "infrastructure_error" and (
            type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 100
            or (status == "hard_gate_failed" and value != 0)):
        raise ValueError("Invalid final score")
    return result


def terminate_evaluator_tree(process):
    """Terminate only descendants of this evaluator, including detached sessions."""
    descendants = []
    if os.name == "posix" and Path("/proc").is_dir():
        seen = {process.pid}
        queue = [process.pid]
        while queue:
            parent = queue.pop()
            for children_file in Path("/proc", str(parent), "task").glob("*/children"):
                try:
                    child_ids = [int(value) for value in children_file.read_text().split()]
                except (OSError, ValueError):
                    continue
                for pid in child_ids:
                    if pid in seen:
                        continue
                    seen.add(pid)
                    try:
                        data = Path("/proc", str(pid), "stat").read_text()
                        start = data.rsplit(")", 1)[1].split()[19]
                    except (OSError, IndexError):
                        continue
                    descendants.append((pid, start))
                    queue.append(pid)
        for pid, expected_start in reversed(descendants):
            try:
                data = Path("/proc", str(pid), "stat").read_text()
                if data.rsplit(")", 1)[1].split()[19] == expected_start:
                    os.kill(pid, signal.SIGKILL)
            except (OSError, IndexError):
                pass
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    else:
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                       capture_output=True, timeout=15)
    process.kill()
    try:
        process.communicate(timeout=2)
    except subprocess.TimeoutExpired:
        # A process outside the captured tree may retain a pipe; never wait forever.
        if process.stdout:
            process.stdout.close()
        if process.stderr:
            process.stderr.close()
        process.wait(timeout=2)


def main():
    parser = argparse.ArgumentParser( allow_abbrev=False)
    parser.add_argument("--output", "--report", dest="report", type=Path,
                        default=Path("eval_result.json"))
    parser.add_argument("--timeout", type=int, default=3600)
    parser.add_argument("--submission", type=Path)
    parser.add_argument("positional_submission", nargs="?", type=Path)
    parser.add_argument('--offline',action='store_true')
    parser.add_argument('--artifacts',type=Path)
    parser.add_argument("--review", type=Path)
    opts = parser.parse_args()
    report = opts.report.resolve()
    if opts.submission is not None and opts.positional_submission is not None:
        parser.error("Supply a positional submission or --submission, not both")
    candidate = opts.submission or opts.positional_submission
    if candidate is None:
        parser.error("A submission directory is required")
    if candidate is not None and report.is_relative_to(candidate.resolve()):
        parser.error("Evaluation report must be outside the submitted files")
    if not 1 <= opts.timeout <= 3600:
        parser.error("Timeout must be between 1 and 3600 seconds")
    report.parent.mkdir(parents=True, exist_ok=True)
    result = dict(task_id='quintet_score_reconstruction', status="infrastructure_error", score=None,
                  passed=None, pass_policy="not_defined_per_specification")
    try:
        from host_preflight import check_environment
        check_environment(ROOT)
        with tempfile.TemporaryDirectory(prefix="host-eval-", dir=report.parent) as folder:
            raw = Path(folder)/"raw.json"
            flag = '--output'
            # Keep the original single-call evidence when recomputing program scores.
            artifacts = (opts.artifacts or report.with_name(report.name + ".artifacts")).resolve()
            if artifacts.is_relative_to(candidate.resolve()):
                raise ValueError("Evidence must stay outside the submission")
            if not opts.review and (artifacts / "judge").is_dir():
                opts.review = artifacts / "judge"
            if opts.review:
                opts.review = opts.review.resolve()
                if report.is_relative_to(opts.review) or opts.review.is_relative_to(candidate.resolve()):
                    raise ValueError("Use a separate organizer review directory")
            if artifacts.exists() and (opts.review or opts.offline or not opts.artifacts):
                artifacts = report.parent / ("artifacts-" + uuid.uuid4().hex)
            opts.artifacts = artifacts
            forwarded = (["--submission"] if flag == "--report" else []) + [str(candidate.resolve())]
            for name, value in vars(opts).items():
                if name in ("report", "timeout", "positional_submission", "submission") or not value:
                    continue
                forwarded.append("--" + name.replace("_", "-"))
                if value is not True:
                    forwarded.append(str(value))
            process = subprocess.Popen([sys.executable, str(ROOT/"tests/evaluator_impl.py"),
                                        flag, str(raw), *forwarded], stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True,
                                       start_new_session=os.name=="posix",
                                       env={**os.environ, "PYTHONDONTWRITEBYTECODE":"1", "TMPDIR":folder})
            try:
                stdout, stderr = process.communicate(timeout=opts.timeout)
            except subprocess.TimeoutExpired:
                terminate_evaluator_tree(process)
                raise
            if process.returncode or not raw.is_file():
                raise RuntimeError((stderr or stdout or "Missing evaluator report")[-3500:])
            candidate_result = normalize(json.loads(raw.read_text(encoding="utf-8-sig")))
            json.dumps(candidate_result, allow_nan=False)
            result = candidate_result
            result["artifacts"]=opts.artifacts.name
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as exc:
        result.update(status="infrastructure_error", score=None, passed=None,
                      error=type(exc).__name__+": "+str(exc)[:4000])
        if "score_100" in result:
            result["score_100"] = None
    report.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+"\n")
    print(json.dumps({key:result.get(key) for key in ("task_id","status","score","passed")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

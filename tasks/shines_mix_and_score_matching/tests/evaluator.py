#!/usr/bin/env python3
"""Evaluate a collected REAPER delivery and its independent render."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
import tomllib

from score_submission import MIX_COMPONENTS, TRACKS, grade, submitted_documents, summarize_measurements

CASE = Path(__file__).resolve().parents[1]
REFERENCE = CASE / "tests/ground_truth"
WAVS = ("mix.wav", *(f"stems/{track}.wav" for track in TRACKS))


class EvaluationError(Exception):
    """The scoring inputs or runtime are unavailable."""


def verify_reference(root):
    files = json.loads((root / "files.json").read_text(encoding="utf-8"))
    required = {"handoff.tsv", "project_data.lua", "score_map.json", "scoring.json",
                "reference_mix.flac", *(f"stems/{track}.flac" for track in TRACKS)}
    for name in sorted(required):
        if name not in files:
            raise EvaluationError(f"Private evaluation manifest has no entry for: {name}")
        entry = files[name]
        path = root / name
        try:
            with path.open("rb") as stream:
                if path.stat().st_size == entry["bytes"]:
                    if hashlib.file_digest(stream, "sha256").hexdigest() == entry["sha256"]:
                        continue
        except FileNotFoundError as exc:
            raise EvaluationError(f"Missing private evaluation file: {name}") from exc
        raise EvaluationError(f"Private evaluation file differs from its manifest: {name}")


def replay_status(root):
    path = root / "native_result.json"
    if path.is_file():
        result = json.loads(path.read_text(encoding="utf-8"))
        status = result["status"]
        message = result.get("message") or status
        if status == "delivery_error":
            return message
        if status != "rendered":
            raise EvaluationError(f"Isolated rendering unavailable: {message}")
    # Independently produced replays without a native receipt remain usable.
    missing = [name for name in ("readback.tsv", *WAVS) if not (root / name).is_file()]
    if missing:
        raise EvaluationError(f"Isolated replay is incomplete: {', '.join(missing)}")
    return None


def run_native(args, project, work, duration):
    profile = args.profile
    if profile is None:
        profile = work / "reaper.ini"
        profile.write_text("[REAPER]\nlinux_audio_mode=2\nrenderclosewhendone=4\n", encoding="utf-8")
    reopen = work / "reopen"
    job = subprocess.run(
        ["xvfb-run", "-a", "env", "LD_PRELOAD=libgtk-3.so.0:libgdk-3.so.0",
         sys.executable, "-B", str(CASE / "tests/native.py"), args.reaper, str(profile),
         str(project), str(reopen), str(args.reference_dir / "project_data.lua"),
         "--duration", str(duration), "--render-timeout-sec", str(args.render_timeout_sec)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        text=True, timeout=2 * args.render_timeout_sec + 300,
    )
    if job.returncode and not (reopen / "native_result.json").is_file():
        raise EvaluationError(f"Native renderer exited {job.returncode}: {job.stderr.strip()[-2000:]}")
    return reopen


def score_delivery(args):
    verify_reference(args.reference_dir)
    answers = json.loads((args.reference_dir / "score_map.json").read_text(encoding="utf-8"))
    recipe = json.loads((args.reference_dir / "scoring.json").read_text(encoding="utf-8"))
    documents = submitted_documents(args.submission, answers, recipe["duration"])
    failures, map_failure, fragments, map_score, map_issues = documents
    missing = [f"Submission: missing {name}" for name in WAVS
               if not (args.submission / name).is_file()]
    project = args.submission / "restored.rpp"
    if not project.is_file():
        return summarize_measurements({}, failures + missing, ["Missing restored.rpp"],
                                      map_failure, fragments, map_score, map_issues)

    if args.rerender is None:
        if failures or missing:
            # The collected files already fail a delivery gate.
            details = summarize_measurements({}, failures + missing, [], map_failure,
                                             fragments, map_score, map_issues)
            details["hard_gates"]["engineering"] = None
            return details
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="reaper-reopen-", dir=args.output.parent) as directory:
            reopen = run_native(args, project, Path(directory).resolve(), recipe["duration"])
            return score_replay(args, reopen, documents, missing)
    return score_replay(args, args.rerender, documents, missing)


def score_replay(args, reopen, documents, missing):
    failures, map_failure, fragments, map_score, map_issues = documents
    try:
        message = replay_status(reopen)
    except (EvaluationError, OSError, ValueError, TypeError, KeyError):
        if not (failures or missing):
            raise
        details = summarize_measurements({}, failures + missing, [], map_failure,
                                         fragments, map_score, map_issues)
        details["hard_gates"]["engineering"] = None
        return details
    if message is not None:
        return summarize_measurements({}, failures + missing, [message], map_failure, fragments, map_score, map_issues)
    for command in (args.ffmpeg, args.ffprobe):
        subprocess.run([command, "-version"], check=True, timeout=15,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    return grade(args.reference_dir, args.submission, reopen, args.ffmpeg, args.ffprobe, documents=documents)


def write_result(path, result):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(result, stream, ensure_ascii=True, indent=2, allow_nan=False)
        stream.write("\n")
    temporary.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--submission", type=Path, required=True)
    parser.add_argument("--rerender", type=Path,
                        help="Reuse an independent render of this exact delivery.")
    parser.add_argument("--reference-dir", type=Path, default=REFERENCE,
                        help="Private ground_truth directory with the verified reference files.")
    parser.add_argument("--reaper", default="/usr/local/bin/reaper")
    parser.add_argument("--profile", type=Path, help="Optional REAPER baseline INI in the verifier image.")
    parser.add_argument("--render-timeout-sec", type=int, default=900,
                        help="Budget for each independent render command.")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--ffprobe", default="ffprobe")
    parser.add_argument("--output", type=Path, default=Path("results/verifier/score.json"))
    args = parser.parse_args()

    task_id = CASE.name
    try:
        task_id = tomllib.loads((CASE / "task.toml").read_text(encoding="utf-8"))["task_id"]
        details = score_delivery(args)
    except (EvaluationError, OSError, ValueError, TypeError, KeyError, ImportError, RuntimeError,
            subprocess.SubprocessError) as exc:
        result = {"task_id": task_id, "status": "evaluation_error", "score": None,
                  "hard_gates": {}, "metrics": {},
                  "details": {"error": f"{type(exc).__name__}: {exc}"}}
        write_result(args.output, result)
        print(result["details"]["error"], file=sys.stderr)
        return 2

    result = {
        "task_id": task_id,
        "status": "hard_gate_failed" if details["gate_failures"] else "scored",
        "score": 100 * details["total"],
        "hard_gates": details["hard_gates"],
        "metrics": {
            "stems": details["stems"],
            "mix": details["mix"],
            "mix_components": details["mix_components"],
            "score_map": details["score_map"],
            "track_minimum": details["track_minimum"],
            "credited_fragments": round(details["score_map"] * len(details["fragments"])),
        },
        "details": details,
    }
    write_result(args.output, result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

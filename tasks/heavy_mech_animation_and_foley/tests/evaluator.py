"""Evaluate independent components and save the score after each measurement."""

import argparse
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

import listening

HERE = Path(__file__).resolve().parent
VISUAL = {"geometry": 20, "physics": 30, "ssim": 21, "iou": 9}
LIMITS = {**VISUAL, "audio": 20}
TRACK_AUDIO = {"impact_difference": 1, "impact_hierarchy": 1, "decay": 1, "spatial": 2}
AUDIO = {"material": 1, "synchronization": 8, **TRACK_AUDIO}
QUESTIONS = {q["id"]: 1 for q in listening.QUESTIONS}
WEIGHTS = {**VISUAL, **AUDIO, **QUESTIONS}
FAILURES = (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError)
PRIMARY = ("T1.mp4", "scene.blend", "delivery.json")
REQUIRED = ("T1.mp4", "scene.blend", "delivery.json", "README.md")


def resolve_submission(path):
    """Prefer the submission root when it holds primary deliverables; avoid stray root README shadowing submission/."""
    root = Path(path).resolve()
    if any((root / name).exists() or (root / name).is_symlink() for name in PRIMARY):
        return root
    legacy = root / "submission"
    if not legacy.is_symlink() and legacy.is_dir() and any(
        (legacy / name).exists() or (legacy / name).is_symlink() for name in PRIMARY
    ):
        return legacy.resolve()
    if any((root / name).exists() or (root / name).is_symlink() for name in REQUIRED):
        return root
    if not legacy.is_symlink() and legacy.is_dir() and any(
        (legacy / name).exists() or (legacy / name).is_symlink() for name in REQUIRED
    ):
        return legacy.resolve()
    return root


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify(*names):
    for row in read(HERE / "GT_FREEZE.json")["files"]:
        if row["path"] in names:
            p = HERE / "ground_truth" / row["path"]
            if (
                p.stat().st_size != row["bytes"]
                or listening.digest(p.read_bytes()) != row["sha256"]
            ):
                raise ValueError("Reference checksum mismatch")


def snapshot(values, details, errors):
    points = {k: values.get(k, 0) for k in WEIGHTS}
    score = math.fsum(points.values())
    parts = {k: points[k] for k in VISUAL}
    parts["audio"] = math.fsum(points[k] for k in (*AUDIO, *QUESTIONS))
    details = details.copy()
    details["audio_checks"] = {
        **details.get("audio_checks", {}),
        "scores": {k: points[k] for k in AUDIO},
        "total": math.fsum(points[k] for k in AUDIO),
    }
    has_infra_error = bool(errors)
    return dict(
        task_id="heavy_mech_animation_and_foley",
        status="infrastructure_error" if has_infra_error else "score_complete",
        score=None if has_infra_error else score,
        raw_score=None if has_infra_error else score,
        observed_subtotal=score,
        max_score=100,
        passed=None,
        hard_gates={"status": "separate"},
        engineering_review="separate",
        compliance_multiplier=None,
        components=parts,
        pending=sorted(errors.keys()) if has_infra_error else [],
        points=points,
        error=errors or None,
        listening_checks={k: points[k] for k in QUESTIONS},
        **details,
    )


def evaluate(args, work):
    sub = resolve_submission(args.submission)
    movie = sub / "T1.mp4"
    pred, ref = work / "pred", work / "ref"
    missing = [n for n in REQUIRED if not (sub / n).is_file() or (sub / n).is_symlink()]
    values, errors = {}, {}
    details = {"missing": missing, "audio_checks": {}}

    def save():
        listening.save(args.output, snapshot(values, details, errors))

    def record(points):
        if any(not 0 <= v <= WEIGHTS[k] for k, v in points.items()):
            raise ValueError("Invalid component")
        values.update(points)
        save()

    def attempt(stage, fn):
        try:
            fn()
            return True
        except FAILURES as exc:
            errors[stage] = type(exc).__name__
            save()
            return False

    def run(script, *params):
        subprocess.run(
            [sys.executable, HERE / "scripts" / script, *params], check=True, timeout=args.timeout
        )

    def capture(folder, path, role):
        subprocess.run(
            [
                args.blender,
                "-b",
                "--factory-startup",
                "-t",
                "3",
                "-Y",
                path,
                "--python-exit-code",
                "1",
                "-P",
                HERE / "scripts/capture.py",
                "--",
                folder,
                role,
            ],
            check=True,
            timeout=min(args.timeout, 1200),
        )

    def review():
        marks = listening.grade(
            read(args.review), listening.digest(movie.read_bytes()), partial=True
        )
        record(marks)

    def audio(track):
        if track:
            verify("gt_anchors.json")
        output = work / ("tracked" if track else "sound")
        output.mkdir()
        try:
            run(
                "audio_metrics.py",
                "--submission",
                sub,
                "--evidence",
                pred if track else work / "none",
                "--output",
                output,
            )
        finally:
            if (output / "material.json").exists():
                record({"material": read(output / "material.json")})
        report = read(output / "audio-metrics.json")
        selected = AUDIO if track else ("material", "synchronization")
        details["audio_checks"].update(
            {k: v for k, v in report.items() if k not in ("scores", "total", "levels", "stereo")}
        )
        if track:
            details["audio_checks"].update(levels=report["levels"], stereo=report["stereo"])
        record({k: report["scores"][k] for k in selected})

    def geometry():
        run("motion.py", ref, pred, work)
        motion = read(work / "geometry.json")
        details["motion"] = motion
        record({"geometry": 20 * motion["similarity"]})

    def measure(name):
        if name == "ssim":
            verify("T1.mp4")
        run("measure.py", ref, pred, work, movie, name)
        data = read(work / (name + ".json"))
        if name == "physics":
            details["physics"] = data
            if (work / "physics_checks.json").exists():
                details["physics_checks"] = read(work / "physics_checks.json")
            record({name: sum(data.values())})
        else:
            record({name: VISUAL[name] * data["value"]})

    film = "T1.mp4" not in missing
    indexed = "delivery.json" not in missing
    scene = indexed and "scene.blend" not in missing
    save()
    if not film:
        record(dict.fromkeys(["ssim", *AUDIO, *QUESTIONS], 0))
    if not scene:
        record(dict.fromkeys([*VISUAL, *TRACK_AUDIO], 0))
    if not indexed:
        record({"synchronization": 0})
    if film:
        if args.review:
            attempt("listening", review)
        attempt("sound", lambda: audio(False))
    if scene and attempt("capture", lambda: capture(pred, sub / "scene.blend", "submission")):
        attempt("scene", lambda: details.update(scene=read(pred / "scene.json")))
        if film:
            attempt("tracked_audio", lambda: audio(True))

        def reference():
            verify("reference_scene.blend", "gt_anchors.json")
            capture(ref, HERE / "ground_truth/reference_scene.blend", "reference")

        if attempt("reference", reference):
            for name in ("physics", "iou", "ssim"):
                if name not in values:
                    attempt(name, lambda name=name: measure(name))
            attempt("geometry", geometry)
    save()
    return snapshot(values, details, errors)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--submission", required=True, type=Path)
    p.add_argument("--output", type=Path, default=Path("eval_result.json"))
    p.add_argument("--blender", default="blender")
    p.add_argument("--timeout", type=int, default=1800, help="Per measurement timeout in seconds")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--review", type=Path)
    group.add_argument("--prepare-clips", type=Path)
    args = p.parse_args()
    if args.timeout <= 0:
        p.error("Timeout must be positive")
    outer = args.submission.resolve()
    sub = resolve_submission(outer)
    for path in (args.review, args.prepare_clips, args.output):
        if path and path.resolve().is_relative_to(outer):
            p.error("Keep evaluation artifacts outside the submission")
    if args.review and args.output.resolve() == args.review.resolve():
        p.error("Use separate review and output paths")
    if args.prepare_clips:
        movie = sub / "T1.mp4"
        if movie.is_symlink() or not movie.is_file():
            p.error("Expected a regular T1.mp4 file")
        listening.prepare(movie, args.prepare_clips)
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        evaluate(args, Path(tmp))
    return 0


if __name__ == "__main__":
    sys.exit(main())

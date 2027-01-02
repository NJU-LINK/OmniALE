"""Grade final damage estimates, source synchronization and commentary linkage."""
from decimal import Decimal
from functools import lru_cache
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory

from canonical_dashboard import build_movie, issued_materials, output_video_size, rendered_frame_times
from dashboard_measure import measure_synchronization, source_time_for, witness_matches
from delivery_checks import strict_json
from gate_errors import CandidateError, InfrastructureError
from review_io import HERE, TASK_ID, arguments, finish, load, run_evaluation
from structured_av import score_av
from av_overlays import _intersects, check_rect, fields


def resolve_materials(path):
    if path is not None and path.is_dir():
        return path
    for candidate in (
        Path("/workspace/materials"),
        Path(f"/srv/omniale-staged/{TASK_ID}/materials"),
        Path(f"/srv/omniale-staged/{TASK_ID}/input"),
        HERE.parent / "environment/materials",
    ):
        if candidate.is_dir():
            return candidate
    return path


def score_damage_taken(estimates, truth):
    thresholds = truth["error_thresholds_percent"]
    bands = truth["points_per_player"]
    players = []
    for player, reference in truth["reference"].items():
        estimate = estimates[player]
        difference = abs(estimate - reference)
        # Compare integer products so estimates on a band boundary get the higher score.
        band = next((i for i, edge in enumerate(thresholds) if difference * 100 <= reference * edge),
                    len(thresholds))
        players.append({"player": player, "estimate": estimate, "reference": reference,
                        "absolute_relative_error_percent": float(Decimal(difference) * 100 / reference),
                        "points": bands[band], "maximum_points": bands[0]})
    return {"points": sum(row["points"] for row in players),
            "maximum_points": bands[0] * len(players), "players": players}


def extra(parser):
    parser.add_argument("--materials", type=Path, default=Path("/workspace/materials"),
                        help="Trusted staged originals used to verify alignment and action evidence")
    parser.add_argument("--render-output", type=Path, help="Save the canonical dashboard movie")
    parser.add_argument("--render-timeout", type=int, default=900,
                        help="Maximum seconds per canonical render attempt")


def synchronization_inputs(args, movie, players):
    width, height = output_video_size(args, movie)
    try:
        view_rects = strict_json(args.submission / "commentary.json")["view_rects"]
        fields(view_rects, set(players), "view_rects")
        for player, rect in view_rects.items():
            check_rect(rect, width, height, player)
            if rect["width"] <= 12 or rect["height"] <= 12:
                raise ValueError(f"{player}: the window must be larger than the border")
        for (left, a), (right, b) in combinations(view_rects.items(), 2):
            if _intersects(a, b):
                raise ValueError(f"{left} intersects {right}")
    except (ValueError, TypeError, KeyError) as exc:
        raise CandidateError(str(exc)) from exc
    return view_rects


def score_component(checks, required_checks, measure):
    rows = {row["check"]: row for row in checks["checks"]}
    if any(rows.get(name, {}).get("status") == "fail" for name in required_checks):
        return {"points": 0, "status": "missing_or_invalid"}
    for name in required_checks:
        row = rows.get(name, {})
        if row.get("status") == "infrastructure_error":
            return {"points": None, "status": "infrastructure_error", "error": row["detail"]}
    if not all(rows.get(name, {}).get("status") == "ok" for name in required_checks):
        return {"points": 0, "status": "missing_or_invalid"}
    try:
        return measure()
    except CandidateError as exc:
        return {"points": 0, "status": "missing_or_invalid", "error": str(exc)}
    except (InfrastructureError, OSError) as exc:
        return {"points": None, "status": "infrastructure_error", "error": str(exc)}
    except Exception as exc:
        return {"points": None, "status": "evaluation_error", "error": f"{type(exc).__name__}: {exc}"}


def evaluate_submission(args, manifest, checks):
    truth = load(HERE / "ground_truth/damage_taken.json")
    anchors = load(HERE / "ground_truth/sync-anchors.json")
    duration = load(HERE / "delivery-contract.json")["delivery"]["reference_duration_s"]
    base_movie = args.submission / "dashboard-base.mp4"
    details = {"canonical_movie_sha256": None}

    @lru_cache(maxsize=1)
    def sources():
        args.materials = resolve_materials(args.materials)
        return issued_materials(args.materials, args.submission, anchors["players"])

    def synchronization():
        rects = synchronization_inputs(args, base_movie, anchors["players"])
        sources()
        return measure_synchronization(base_movie, rects, anchors, duration,
            ffmpeg=args.ffmpeg, ffprobe=args.ffprobe, timeout=args.tool_timeout, materials=args.materials)

    def av_linkage():
        materials = sources()
        with TemporaryDirectory(prefix="omniale-dashboard-") as scratch:
            try:
                movie, data, digest = build_movie(args, Path(scratch), TASK_ID, duration)
            except (CandidateError, InfrastructureError) as exc:
                status = "fail" if isinstance(exc, CandidateError) else "infrastructure_error"
                checks["checks"].append({"check": "canonical_video_decode", "status": status,
                                         "critical": False, "detail": str(exc)[:3000]})
                raise
            checks["checks"].append({"check": "canonical_video_decode", "status": "ok", "critical": False,
                                     "detail": "Full FFmpeg decode and overlay render succeeded"})
            details["canonical_movie_sha256"] = digest

            def verify_action(view, time):
                return witness_matches(movie, data["view_rects"][view], materials[view], time,
                                       ffmpeg=args.ffmpeg, ffprobe=args.ffprobe,
                                       source_time_s=source_time_for(anchors, view, time),
                                       timeout=args.tool_timeout)

            return score_av(data, verify_action, frame_times=rendered_frame_times(args, movie),
                            view_matches=verify_action)

    details["damage_taken"] = score_component(checks, ("required:damage_taken.json", "damage_taken_json"),
        lambda: score_damage_taken(strict_json(args.submission / "damage_taken.json"), truth))
    dashboard_files = ("required:dashboard-base.mp4", "required:commentary.json")
    details["synchronization"] = score_component(checks,
        dashboard_files + ("media:dashboard-base.mp4:video",), synchronization)
    details["av_linkage"] = score_component(checks,
        dashboard_files + ("media:dashboard-base.mp4", "audible_soundtrack", "commentary_json"), av_linkage)

    component_ids = [item["id"] for item in load(HERE / "rubric.yaml")["components"]]
    components = {key: details[key]["points"] for key in component_ids}
    failed = next((key for key in component_ids if components[key] is None), None)
    error = {"type": details[failed]["status"], "message": f"{failed}: {details[failed]['error']}"} if failed else None
    return finish(args, manifest, components, details, checks, error=error)


def main():
    return run_evaluation(arguments(extra), evaluate_submission)


if __name__ == "__main__":
    main()

"""Produce and identify the evaluator's canonical overlay render."""
import hashlib
import json
from decimal import Decimal
from pathlib import Path
import shutil
import subprocess
import tempfile

from gate_errors import CandidateError, InfrastructureError, run_tool
from structured_av import load_commentary
from av_overlays import write_ass


def resolve_tool(tool):
    resolved = shutil.which(tool) if tool else None
    if resolved is None:
        raise InfrastructureError("FFmpeg and FFprobe must be available")
    return str(Path(resolved).resolve())


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def issued_materials(root, submission, players):
    root = root.resolve()
    if root.is_relative_to(submission):
        raise InfrastructureError("Trusted material root must be outside the submission")
    manifest = json.loads((Path(__file__).resolve().parents[1] / "materials.json").read_text(encoding="utf-8"))
    expected = {row["path"]: row for row in manifest["files"]}
    paths = {}
    for player in players:
        name = player + ".mp4"
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size != expected[name]["bytes"]:
            raise InfrastructureError("Missing or wrong trusted source view: " + name)
        if file_digest(path) != expected[name]["sha256"]:
            raise InfrastructureError("Trusted source hash differs: " + name)
        paths[player] = path
    return paths


def output_video_size(args, path):
    command = [resolve_tool(args.ffprobe), "-v", "error", "-select_streams", "v:0",
               "-show_entries", "stream=width,height,start_time,sample_aspect_ratio", "-of", "json", path]
    result = run_tool(command, args.tool_timeout, args.infrastructure_attempts)
    stream = json.loads(result.stdout)["streams"][0]
    width, height = stream["width"], stream["height"]
    if width % 2 or height % 2 or stream.get("sample_aspect_ratio", "1:1") not in ("1:1", "N/A"):
        raise CandidateError("Use an even-sized output raster with square pixels")
    if Decimal(stream.get("start_time", "0")) != 0:
        raise CandidateError("The first displayed frame must start at 0 on the reference playback clock")
    return width, height


def build_movie(args, work, task_id, duration):
    base = args.submission / "dashboard-base.mp4"
    video_path = work / "dashboard.mp4"
    ass = work / "overlays.ass"
    if args.render_timeout <= 0:
        raise InfrastructureError("Render timeout must be positive")
    if args.render_output and args.render_output.resolve().is_relative_to(args.submission):
        raise InfrastructureError("Render output must be outside the submission")
    if args.render_output and args.render_output.resolve() == args.output.resolve():
        raise InfrastructureError("Render and score result must use distinct paths")
    width, height = output_video_size(args, base)
    try:
        data = load_commentary(args.submission / "commentary.json", task_id, duration, width, height)
        write_ass(data, width, height, ass)
    except (ValueError, KeyError, TypeError, UnicodeError) as exc:
        raise CandidateError(str(exc)) from exc

    # Use a controlled cwd so ASS paths with spaces or drive prefixes cannot be parsed as filter expressions.
    command = [resolve_tool(args.ffmpeg), "-nostdin", "-hide_banner", "-v", "error", "-xerror", "-y",
               "-threads", "2", "-i", str(base), "-map", "0:v:0", "-map", "0:a:0",
               "-map_metadata", "-1", "-map_chapters", "-1", "-filter_threads", "1", "-vf", "ass=overlays.ass",
               "-fps_mode", "passthrough", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "14",
               "-pix_fmt", "yuv420p", "-threads", "3", "-c:a", "copy", video_path.name]
    for attempt in range(args.infrastructure_attempts):
        try:
            result = subprocess.run(command, cwd=work, capture_output=True, text=True, encoding="utf-8",
                                    errors="replace", timeout=args.render_timeout)
        except (OSError, subprocess.TimeoutExpired) as exc:
            if attempt + 1 == args.infrastructure_attempts:
                raise InfrastructureError(f"Canonical render did not complete: {exc}") from exc
            continue
        if result.returncode == 0:
            break
        message = result.stderr[-3000:]
        if result.returncode >= 0 and any(token in message.lower() for token in (
                "invalid data found", "error while decoding", "corrupt decoded frame")):
            raise CandidateError("Dashboard base cannot be fully decoded: " + message)
        if attempt + 1 == args.infrastructure_attempts:
            raise InfrastructureError("Canonical overlay rendering failed: " + message)
    digest = file_digest(video_path)
    if args.render_output:
        destination = args.render_output.resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
            staged = Path(handle.name)
        try:
            shutil.copyfile(video_path, staged)
            staged.replace(destination)
        finally:
            staged.unlink(missing_ok=True)
    return video_path, data, digest


def rendered_frame_times(args, movie):
    command = [resolve_tool(args.ffprobe), "-v", "error", "-select_streams", "v:0",
               "-show_packets", "-show_entries", "packet=pts_time", "-of", "json", movie]
    result = run_tool(command, args.tool_timeout, args.infrastructure_attempts)
    times = sorted(Decimal(packet["pts_time"]) for packet in json.loads(result.stdout)["packets"])
    if len(times) < 2 or times[0] != 0 or len(set(times)) != len(times):
        raise InfrastructureError("Canonical video needs distinct display timestamps starting at zero")
    return times

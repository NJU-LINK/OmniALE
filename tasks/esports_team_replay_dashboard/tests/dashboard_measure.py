"""Verify dashboard synchronization and player views against source media."""

from bisect import bisect_left, bisect_right
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
import math
from pathlib import Path
import subprocess

from gate_errors import CandidateError, InfrastructureError, run_tool

POINTS_PER_CHECKPOINT = 3
VIEW_WIDTH = 32
VIEW_HEIGHT = 18
VIEW_MAE_LIMIT = 13
CLOCK_WIDTH = 28
CLOCK_HEIGHT = 10
REFERENCE_CLOCK_ERROR_LIMIT = 12


def run_binary(command, timeout, *, reference=False):
    """Separate missing tools and frozen source failures from defective output."""
    try:
        result = subprocess.run([str(part) for part in command], capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise InfrastructureError(f"Unable to extract video samples: {error}") from error
    if result.returncode:
        detail = result.stderr.decode("utf-8", "replace")[-1800:]
        if reference or result.returncode < 0 or any(
            marker in detail.lower() for marker in ("cannot allocate", "unknown decoder", "no such filter",
            "resource temporarily unavailable")
        ):
            raise InfrastructureError(f"Unable to extract video samples: {detail}")
        raise CandidateError(f"Unable to decode the submitted video: {detail}")
    return result.stdout


def video_info(video, ffprobe, timeout):
    result = run_tool([
        ffprobe, "-v", "error", "-select_streams", "v:0", "-show_packets",
        "-show_streams", "-show_entries", "packet=pts_time:stream=width,height,start_time",
        "-of", "json", video,
    ], timeout=timeout)
    data = json.loads(result.stdout)
    try:
        stream = data["streams"][0]
        width, height = int(stream["width"]), int(stream["height"])
        start = float(stream.get("start_time", 0))
        times = sorted(set(round(float(p["pts_time"]) - start, 6)
                           for p in data["packets"] if p.get("pts_time") not in (None, "N/A")))
        times = [t for t in times if math.isfinite(t) and t >= 0]
    except (KeyError, ValueError, IndexError) as exc:
        raise CandidateError("Video has no readable dimensions or presentation timestamps") from exc
    if not times:
        raise CandidateError("Video contains no presentation timestamps")
    return width, height, times


def frame_at(video, pts, ffmpeg, width, height, timeout, *, reference=False, vf="format=gray"):
    # Seek just before the known presentation timestamp to select its actual frame.
    start = max(0, pts - 0.0001)
    data = run_binary([
        ffmpeg, "-nostdin", "-v", "error", "-threads", "1", "-ss", f"{start:.6f}",
        "-i", video, "-map", "0:v:0", "-an", "-filter_threads", "1", "-vf", vf,
        "-frames:v", "1", "-c:v", "rawvideo", "-threads", "1", "-f", "rawvideo", "-",
    ], timeout, reference=reference)
    if len(data) == width * height:
        return data
    if not data:
        return None
    raise InfrastructureError("Unexpected decoded frame size")


def nearest_index(times, target):
    index = bisect_left(times, target)
    return min((k for k in (index - 1, index) if 0 <= k < len(times)),
               key=lambda k: (abs(times[k] - target), k))


def _axis(start, span, output_size, limit):
    positions = [max(0, min(limit - 1, start + (index + 0.5) * span / output_size - 0.5))
                 for index in range(output_size)]
    return [(int(p), min(limit - 1, int(p) + 1), p - int(p)) for p in positions]


def resample(frame, width, height, rect, out_width, out_height):
    """Bilinearly normalize native or rendered rectangles to the same scale."""
    x, y, w, h = rect
    columns = _axis(x, w, out_width, width)
    rows = _axis(y, h, out_height, height)
    out = bytearray()
    for ay, by, wy in rows:
        top, bottom = ay * width, by * width
        for ax, bx, wx in columns:
            v = (frame[top + ax] * (1 - wx) + frame[top + bx] * wx) * (1 - wy)
            v += (frame[bottom + ax] * (1 - wx) + frame[bottom + bx] * wx) * wy
            out.append(round(v))
    return bytes(out)


def rectangle_coordinates(rect, width, height):
    x, y, w, h = (rect[k] for k in ("x", "y", "width", "height"))
    if not (0 <= x < x + w <= width and 0 <= y < y + h <= height):
        raise CandidateError("View rectangle is outside the movie")
    return x, y, w, h


def _average_error(left, right):
    return sum(abs(x - y) for x, y in zip(left, right, strict=True)) / len(left)


def view_signature(frame, width, height, rect):
    # Aggregate a neighborhood around each grid location. Single pixels are
    # unstable when the dashboard resizes a source through another codec.
    scaled = resample(frame, width, height, rect, 4 * VIEW_WIDTH, 4 * VIEW_HEIGHT)
    stride = VIEW_WIDTH * 4
    out = bytearray()
    for row in range(0, VIEW_HEIGHT * 4, 4):
        for col in range(0, VIEW_WIDTH * 4, 4):
            out.append(round(sum(scaled[(row + d) * stride + col + e]
                                 for d in range(4) for e in range(4)) / 16))
    return bytes(out)


def _clock_region(rect, native_roi, source_size):
    x, y, w, h = rect
    sx, sy, sw, sh = native_roi
    ow, oh = source_size
    return x + sx * w / ow, y + sy * h / oh, sw * w / ow, sh * h / oh


def _view_present(source_rows, rendered_view):
    return any(_average_error(rendered_view, signature) <= VIEW_MAE_LIMIT
               for signature in source_rows["pictures"])


def _clock_pattern(pixels):
    # Remove local horizontal background and normalize contrast. This keeps
    # digit crests useful after the tiny HUD is rescaled and re-encoded.
    result = []
    for y in range(CLOCK_HEIGHT):
        row = pixels[y * CLOCK_WIDTH:(y + 1) * CLOCK_WIDTH]
        for x, value in enumerate(row):
            neighbors = row[max(0, x - 3):x + 4]
            result.append(max(0, value - min(neighbors)))
    contrast = max(10, sorted(result)[9 * len(result) // 10])
    return bytes(min(255, round(v * 90 / contrast)) for v in result)


def _read_clock(source_rows, rendered_view, rendered_clock):
    glyph_matches = {}
    for row in source_rows["clocks"]:
        reading = row["clock_s"]
        glyph_error = _average_error(rendered_clock, row["pattern"])
        view_error = _average_error(rendered_view, row["picture"])
        if glyph_error > 36 or view_error > 28:
            continue
        combined_error = view_error + glyph_error / 3
        glyph_matches[reading] = min(glyph_matches.get(reading, combined_error), combined_error)
    candidates = sorted((error, reading) for reading, error in glyph_matches.items())
    if not candidates:
        return None
    if len(candidates) > 1 and candidates[1][0] - candidates[0][0] < 1:
        return None
    return candidates[0][1]


def _source_samples(video, anchors, spec, ffmpeg, timeout):
    x, y, w, h = anchors["clock_crop"]
    filters = (
        "[0:v]fps=10,format=gray,split[for_view][for_clock];"
        f"[for_view]scale={VIEW_WIDTH}:{VIEW_HEIGHT}:flags=bilinear,setsar=1[v];"
        f"[for_clock]crop={w}:{h}:{x}:{y}:exact=1,"
        f"scale={CLOCK_WIDTH}:{CLOCK_HEIGHT}:flags=bilinear,setsar=1,"
        f"pad={VIEW_WIDTH}:{VIEW_HEIGHT}:0:0[c];[v][c]hstack[m]"
    )
    data = run_binary([
        ffmpeg, "-nostdin", "-v", "error", "-threads", "1",
        "-ss", f'{spec["source_start_s"]:.6f}', "-i", video,
        "-filter_complex_threads", "1", "-filter_complex", filters, "-map", "[m]",
        "-an", "-t", f'{spec["source_duration_s"]:.6f}', "-threads", "1",
        "-c:v", "rawvideo", "-f", "rawvideo", "-",
    ], timeout, reference=True)
    stride = VIEW_WIDTH * 2
    frame_size = stride * VIEW_HEIGHT
    frames = [memoryview(data)[i:i + frame_size] for i in range(0, len(data), frame_size)]
    if not frames or len(data) % frame_size:
        raise InfrastructureError(f"No complete frames in source checkpoint for {video.name}")
    pictures = [
        b"".join(frame[j:j + VIEW_WIDTH] for j in range(0, frame_size, stride))
        for frame in frames[::spec["view_step_frames"]]
    ]
    clocks = []
    for label in spec.get("clock_samples", []):
        try:
            frame = frames[label["frame"]]
        except IndexError as error:
            raise InfrastructureError(f"Missing clock reference frame for {video.name}") from error
        pixels = b"".join(frame[j + VIEW_WIDTH:j + VIEW_WIDTH + CLOCK_WIDTH]
                          for j in range(0, stride * CLOCK_HEIGHT, stride))
        picture = b"".join(frame[j:j + VIEW_WIDTH] for j in range(0, frame_size, stride))
        clocks.append({"clock_s": label["clock_s"], "pattern": _clock_pattern(pixels), "picture": picture})
    return {"pictures": pictures, "clocks": clocks}


def synchronization_samples(checkpoint, reference_player, target):
    if checkpoint["kind"] != "clock":
        return [(target, None)]
    spec = checkpoint["players"][reference_player]
    shared_clocks = set.intersection(*[
        {row["clock_s"] for row in source["clock_samples"]}
        for source in checkpoint["players"].values()
    ])
    annotated = [(spec["source_start_s"] + row["frame"] / 10, row["clock_s"])
                 for row in spec["clock_samples"] if row["clock_s"] in shared_clocks]
    if not annotated:
        raise InfrastructureError("Synchronization checkpoint has no common source clock")
    ordered = sorted(annotated, key=lambda sample: (abs(sample[0] - target), sample[0]))
    return [sample for sample in ordered if abs(sample[0] - ordered[0][0]) <= 1.01]


def measure_synchronization(video, view_rects, anchors, duration, *, ffmpeg, ffprobe,
                            timeout=120, materials=None):
    if materials is None or not Path(materials).is_dir():
        raise InfrastructureError("The verified evaluator input materials directory is required")
    width, height, times = video_info(video, ffprobe, timeout)
    players = anchors["players"]
    if set(view_rects) != set(players):
        raise CandidateError("View map must contain every expected player")
    if len(times) < 10:
        raise CandidateError("Video must contain at least ten distinct frames")
    rectangles = {p: rectangle_coordinates(view_rects[p], width, height) for p in players}
    reference_player = players[0]
    source = Path(materials) / f"{reference_player}.mp4"
    source_width, source_height, source_times = video_info(source, ffprobe, timeout)
    measurements = []

    @lru_cache(maxsize=8)
    def decoded(index):
        return frame_at(video, times[index], ffmpeg, width, height, timeout)

    checkpoints = anchors["checkpoints"]
    for checkpoint_index, reference in enumerate(checkpoints):
        kind = reference["kind"]
        with ThreadPoolExecutor(max_workers=min(3, len(players))) as pool:
            references = list(pool.map(
                lambda p: _source_samples(Path(materials) / f"{p}.mp4", anchors,
                                          reference["players"][p], ffmpeg, timeout),
                players,
            ))
        source_rows = dict(zip(players, references, strict=True))
        target = source_times[-1] * checkpoint_index / (len(checkpoints) - 1)
        samples = synchronization_samples(reference, reference_player, target)
        point = 0
        attempts = []
        for sample_at, annotated_clock in samples:
            index = nearest_index(times, sample_at)
            if any(row["frame"] == index for row in attempts):
                continue
            at = times[index]
            source_at = source_times[max(0, bisect_right(source_times, at + 0.000001) - 1)]
            source_frame = frame_at(source, source_at, ffmpeg, source_width, source_height, timeout, reference=True)
            if source_frame is None:
                raise InfrastructureError(f"Reference frame unavailable at {source_at:.6f} s")
            source_view = view_signature(source_frame, source_width, source_height,
                                         (0, 0, source_width, source_height))
            source_clock = None
            expected_clock = annotated_clock
            if kind == "clock":
                source_clock = _clock_pattern(resample(source_frame, source_width, source_height,
                                                       anchors["clock_crop"], CLOCK_WIDTH, CLOCK_HEIGHT))
                if abs(source_at - sample_at) > 0.15:
                    expected_clock = _read_clock(source_rows[reference_player], source_view, source_clock)

            frame = decoded(index)
            present, clocks = {}, {}
            same_reference_frame = False
            reference_clock_error = None
            for player in players:
                clocks[player] = None
                present[player] = False
                if frame is None:
                    continue
                rectangle = rectangles[player]
                picture = view_signature(frame, width, height, rectangle)
                present[player] = _view_present(source_rows[player], picture)
                if player == reference_player:
                    same_reference_frame = _average_error(picture, source_view) <= VIEW_MAE_LIMIT
                if kind != "clock" or not present[player]:
                    continue
                roi = _clock_region(rectangle, anchors["clock_crop"], anchors["source_sizes"][player])
                clock = _clock_pattern(resample(frame, width, height, roi, CLOCK_WIDTH, CLOCK_HEIGHT))
                if player == reference_player:
                    reference_clock_error = _average_error(clock, source_clock)
                else:
                    clocks[player] = _read_clock(source_rows[player], picture, clock)
            readable = all(present.values()) and (kind != "clock" or (
                expected_clock is not None and reference_clock_error is not None
                and all(clocks[player] is not None for player in players[1:])
            ))
            attempts.append({"frame": index, "pts_s": at, "offset_s": sample_at - samples[0][0],
                             "source_pts_s": source_at, "expected_clock_s": expected_clock,
                             "reference_frame_matches": same_reference_frame,
                             "reference_clock_error": reference_clock_error,
                             "present": present, "clock_s": clocks, "readable": readable})
            if readable:
                matching_clock = kind != "clock" or (
                    all(clocks[player] == expected_clock for player in players[1:])
                    and reference_clock_error <= REFERENCE_CLOCK_ERROR_LIMIT
                )
                point = POINTS_PER_CHECKPOINT if same_reference_frame and matching_clock else 0
                # A readable disagreement is conclusive.
                break
        measurements.append({"kind": kind, "preselected_frame": nearest_index(times, samples[0][0]),
                             "points": point, "attempts": attempts})
    return {"points": sum(row["points"] for row in measurements), "maximum_points": POINTS_PER_CHECKPOINT * len(checkpoints),
            "checks": measurements, "samples": measurements}


def source_time_for(anchors, player, time_s):
    return max(0, float(time_s) + anchors["source_offsets_s"][player])


def witness_matches(video, view_rect, source, t_s, *, ffmpeg, source_time_s=None,
                    ffprobe=None, timeout=120):
    if ffprobe is None:
        ffprobe = str(Path(ffmpeg).with_name("ffprobe" + Path(ffmpeg).suffix))
    width, height, times = video_info(video, ffprobe, timeout)
    source_width, source_height, source_pts = video_info(source, ffprobe, timeout)
    at = times[nearest_index(times, float(t_s))]
    ref_at = float(t_s if source_time_s is None else source_time_s)
    candidate_frame = frame_at(video, at, ffmpeg, width, height, timeout)
    if candidate_frame is None:
        return False
    actual = view_signature(candidate_frame, width, height, rectangle_coordinates(view_rect, width, height))
    for bias in (0, -0.15, 0.15, -0.30, 0.30, -0.55, 0.55, -0.8, 0.8, -1.05, 1.05):
        t = source_pts[nearest_index(source_pts, ref_at + bias)]
        original = frame_at(source, t, ffmpeg, source_width, source_height, timeout, reference=True)
        if original is None:
            continue
        expected = view_signature(original, source_width, source_height, (0, 0, source_width, source_height))
        if _average_error(actual, expected) <= VIEW_MAE_LIMIT:
            return True
    return False

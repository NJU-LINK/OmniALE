#!/usr/bin/env python3
"""Score Joneses video and audio CSVs under the case specification."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from fractions import Fraction
from pathlib import Path

CASE = Path(__file__).resolve().parents[1]
GROUND_TRUTH = CASE / "tests/ground_truth"
WINDOWS_FILENAME = "audio_picture_windows.json"
MILLISECOND = Decimal("0.001")
# ffprobe format durations of the distributed files, rounded to milliseconds.
EDIT_DURATION_MS = 180000
SOURCE_DURATIONS_MS = dict(zip(
    (f"source-{number:02d}.mp4" for number in range(1, 9)),
    (1349933, 1139467, 1028733, 1069867, 1130333, 1303133, 1301867, 1371000),
))
GRID_SIZE = 4
VIDEO_FIELDS = ["video_segment_id", "edit_interval", "source_file", "source_interval", "change_labels", "position_sequence"]
AUDIO_FIELDS = ["audio_segment_id", "edit_interval", "source_file", "source_interval", "linked_video_segment_id"]
ENGLISH_LABELS = {
    "无": "none",
    "旋转": "rotation",
    "拉伸／压缩": "nonuniform_scale",
    "水平翻转": "horizontal_flip",
    "竖直翻转": "vertical_flip",
    "变速": "speed_change",
    "倒放": "reverse",
    "窗口平移": "window_translation",
}
VALID_LABELS = frozenset(ENGLISH_LABELS.values())
MISSING = "no_source"
IOU_FLOOR = Fraction(1, 2)
# V062: first stable frame of the castle shot (f17122 at 15 fps), in ms.
V062_STATIC_MS = (1141467, 1303133)
V062_DURATION_MS = 16800
HARD_GATE_FAILURE_SCORE = 0
ZERO = (0, Fraction(0))


def _invalid_constant(value):
    raise ValueError(f"Non-finite value: {value}")


def load_json(value):
    try:
        return json.loads(value, parse_float=Decimal, parse_constant=_invalid_constant)
    except InvalidOperation as error:
        raise ValueError("JSON number is outside the decimal representation range") from error


def interval(value):
    """Round nonnegative seconds HALF_UP once to integer milliseconds."""
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError("Interval must be JSON [start,end]")
    if any(isinstance(x, bool) or not isinstance(x, (int, Decimal)) for x in value):
        raise ValueError("Times must be finite numbers")
    if any(isinstance(x, Decimal) and not x.is_finite() for x in value):
        raise ValueError("Times must be finite numbers")
    a, b = value
    if a < 0 or b <= a:
        raise ValueError("Interval must satisfy 0 <= start < end")
    # Round before converting to integers so large exponents never expand into powers of ten.
    try:
        result = tuple(int(Decimal(x).quantize(MILLISECOND, rounding=ROUND_HALF_UP) * 1000)
                       for x in value)
    except InvalidOperation as error:
        raise ValueError("Time is outside the millisecond representation range") from error
    if result[1] <= result[0]:
        raise ValueError("Interval must have positive duration after millisecond quantization")
    return result


def iou(a, b):
    if a is None or b is None:
        return Fraction(0)
    overlap = max(0, min(a[1], b[1]) - max(a[0], b[0]))
    # Union, rather than enclosing length (different only when disjoint).
    return Fraction(overlap, a[1] - a[0] + b[1] - b[0] - overlap)


def _key(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def parse_row(raw, number, kind="video"):
    video = kind == "video"
    if kind not in {"video", "audio"}:
        raise ValueError("kind must be video or audio")
    source_file = raw.get("source_file") or ""
    row = {"row": number, "kind": kind, "id": raw.get("video_segment_id" if video else "audio_segment_id") or "",
           "movie": None, "file": source_file, "source": None,
           "missing": source_file == MISSING, "positions": (),
           "link": (raw.get("linked_video_segment_id") or "") if not video else "",
           "tags": (), "labels_valid": False, "errors": [], "label_errors": []}
    for field, target in (("edit_interval", "movie"), ("source_interval", "source")):
        if row["missing"] and target == "source":
            if raw.get(field) != "":
                row["errors"].append("source_interval must be empty for a no_source row")
            continue
        try:
            row[target] = interval(load_json(raw.get(field)))
            limit = EDIT_DURATION_MS if target == "movie" else SOURCE_DURATIONS_MS.get(source_file)
            if limit is not None and row[target][1] > limit:
                raise ValueError("Interval end exceeds the corresponding media duration")
        except (ValueError, TypeError) as error:
            row["errors"].append(f"{field}: {error}")
    if not row["missing"] and source_file not in SOURCE_DURATIONS_MS:
        row["errors"].append("source_file must be an issued source filename or no_source")
    if not video and row["missing"] and (raw.get("linked_video_segment_id") is None or row["link"]):
        row["errors"].append("linked_video_segment_id must be empty for a no_source audio row")
    if None in raw:
        row["errors"].append("Row contains extra cells")
    if video:
        try:
            positions = load_json(raw.get("position_sequence"))
            if not isinstance(positions, list) or not positions:
                raise ValueError("Positions must be a nonempty two-dimensional JSON sequence")
            for p in positions:
                if (not isinstance(p, list) or len(p) != 2 or
                        any(type(x) not in (int, Decimal) or not 1 <= x <= GRID_SIZE
                            or x != int(x) for x in p)):
                    raise ValueError(f"Positions must have integer row and column coordinates from 1 to {GRID_SIZE}")
            row["positions"] = tuple(tuple(map(int, p)) for p in positions)
            if any(a == b for a, b in zip(positions, positions[1:])):
                raise ValueError("Do not repeat the position while it remains unchanged")
        except (ValueError, TypeError) as error:
            row["errors"].append(f"position_sequence: {error}")
        if row["missing"]:
            row["labels_valid"] = raw.get("change_labels") == ""
            if not row["labels_valid"]:
                row["errors"].append("change_labels must be empty for a no_source row")
        else:
            try:
                tags = load_json(raw.get("change_labels"))
                if not isinstance(tags, list) or not tags or any(not isinstance(t, str) for t in tags):
                    raise ValueError("change_labels must be a nonempty JSON string list")
                distinct_tags = set(tags)
                if len(distinct_tags) != len(tags):
                    raise ValueError("Each change_labels tag may appear only once")
                row["tags"] = tuple(sorted(distinct_tags))
                if not distinct_tags.issubset(VALID_LABELS) or ("none" in tags and len(tags) != 1):
                    raise ValueError("Undefined tag or none combined with another tag")
                row["labels_valid"] = True
            except (ValueError, TypeError) as error:
                row["label_errors"].append(str(error))
    # IDs, label content and physical CSV row numbers never enter location keys.
    row["key"] = _key([row["movie"], row["file"], row["source"], row["positions"], row["errors"]])
    return row


def _check_row_ids(rows):
    counts = Counter(row["id"] for row in rows)
    checked = []
    for row in rows:
        if not row["id"].strip() or counts[row["id"]] != 1:
            message = "Segment ID must not be blank" if not row["id"].strip() else "Duplicate segment ID within the same ledger"
            row = {**row, "errors": [*row["errors"], message]}
        checked.append(row)
    return checked


def _reference_checks(rows, kind):
    if not rows:
        raise ValueError(f"{kind} reference is empty")
    seen = set()
    for row in _check_row_ids(rows):
        if row["kind"] != kind or row["errors"] or row["label_errors"]:
            raise ValueError(f"Invalid {kind} reference row {row['row']}: {row['errors'] + row['label_errors']}")
        if kind == "video":
            if row["key"] in seen:
                raise ValueError("Video reference contains duplicate items indistinguishable by localization fields")
            seen.add(row["key"])


def read_csv(path, kind="video", reference=False):
    fields = VIDEO_FIELDS if kind == "video" else AUDIO_FIELDS
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if reader.fieldnames != fields:
            raise ValueError("CSV column names and order must be: " + ",".join(fields))
        rows = [parse_row(raw, number, kind) for number, raw in enumerate(reader, 2)]
    if reference:
        _reference_checks(rows, kind)
    return rows


def video_location_candidate(prediction, reference):
    if prediction["positions"] != reference["positions"]:
        return None
    return _picture_interval_points(prediction, reference)


def _source_iou(prediction, reference):
    proposed = prediction["source"]
    if proposed is not None and reference["kind"] == "video" and reference["id"] == "V062":
        first, last = V062_STATIC_MS
        # Align the window's left edge to the prediction where possible. This
        # gives maximum intersection for either a shorter or longer proposal.
        start = min(max(proposed[0], first), last - V062_DURATION_MS)
        return iou(proposed, (start, start + V062_DURATION_MS))
    return iou(proposed, reference["source"])


def _picture_interval_points(prediction, reference):
    if prediction["errors"]:
        return None
    c = iou(prediction["movie"], reference["movie"])
    if c < IOU_FLOOR or prediction["file"] != reference["file"]:
        return None
    if reference["missing"]:
        return 100 * c
    u = _source_iou(prediction, reference)
    return 100 * c * u if u >= IOU_FLOOR else None



def video_candidate(prediction, reference):
    if not prediction["labels_valid"] or prediction["tags"] != reference["tags"]:
        return None
    return video_location_candidate(prediction, reference)


def error_target(prediction, references):
    """Identify a unique likely target for diagnostics on unmatched rows."""
    movie_ious = [iou(prediction["movie"], ref["movie"]) for ref in references]
    source_evidence = {}
    for j, ref in enumerate(references):
        u = _source_iou(prediction, ref) if prediction["file"] == ref["file"] else Fraction(0)
        if u > 0:
            source_evidence[j] = (u, movie_ious[j])
    if source_evidence:
        strongest = max(source_evidence.values())
        targets = [j for j, evidence in source_evidence.items() if evidence == strongest]
        return targets[0] if len(targets) == 1 and max(strongest) >= IOU_FLOOR else None
    targets = [j for j, c in enumerate(movie_ious) if c >= IOU_FLOOR]
    if prediction["kind"] == "video" and prediction["positions"]:
        same_positions = [j for j in targets
                          if prediction["positions"] == references[j]["positions"]]
        if same_positions:
            targets = same_positions
    return targets[0] if len(targets) == 1 else None


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1])


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def optimal_matching(nrows, nrefs, edges):
    """Hungarian assignment prioritizing valid match count, then total points.

    All rows/references must already be in canonical location order. Zero-cost
    dummy columns make each submission optional. Edge weights are compared as
    (hit count, exact row points).
    """
    if not nrows or not nrefs or not edges:
        return {}
    columns = nrefs + nrows
    u, v = [ZERO] * (nrows + 1), [ZERO] * (columns + 1)
    p, way = [0] * (columns + 1), [0] * (columns + 1)
    for row in range(1, nrows + 1):
        p[0] = row
        minimum, used = [None] * (columns + 1), [False] * (columns + 1)
        j0 = 0
        while True:
            used[j0] = True
            i0, delta, j1 = p[j0], None, 0
            for j in range(1, columns + 1):
                if used[j]:
                    continue
                weight = edges.get((i0 - 1, j - 1), ZERO)
                current = _sub(_sub(_sub(ZERO, weight), u[i0]), v[j])
                if minimum[j] is None or current < minimum[j]:
                    minimum[j], way[j] = current, j0
                if delta is None or minimum[j] < delta:
                    delta, j1 = minimum[j], j
            for j in range(columns + 1):
                if used[j]:
                    u[p[j]] = _add(u[p[j]], delta)
                    v[j] = _sub(v[j], delta)
                elif minimum[j] is not None:
                    minimum[j] = _sub(minimum[j], delta)
            j0 = j1
            if not p[j0]:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if not j0:
                break
    return {p[j] - 1: j - 1 for j in range(1, nrefs + 1)
            if p[j] and (p[j] - 1, j - 1) in edges}


def _canonical_order(row):
    return (row["movie"] or (-1, -1), row["file"], row["source"] or (-1, -1),
            row["positions"], row.get("link_key", ""), row["key"])


def audio_candidate(prediction, reference):
    if prediction["errors"] or prediction["file"] != reference["file"]:
        return None
    c = iou(prediction["movie"], reference["movie"])
    if c < IOU_FLOOR:
        return None
    if reference["missing"]:
        return 100 * c
    if prediction["video_target"] is None or prediction["video_target"] != reference["video_target"]:
        return None
    if reference["id"] not in prediction["covered_events"]:
        return None
    u = iou(prediction["source"], reference["source"])
    return 100 * c * u if u >= IOU_FLOOR else None


def _match_rows(predictions, references, candidate, row_ties=None):
    rows = sorted(range(len(predictions)), key=lambda i: (
        _canonical_order(predictions[i]), row_ties[i] if row_ties is not None else ()))
    refs = sorted(range(len(references)), key=lambda j: _canonical_order(references[j]))
    edges = {}
    for i, prediction_index in enumerate(rows):
        for j, reference_index in enumerate(refs):
            value = candidate(predictions[prediction_index], references[reference_index])
            if value is not None:
                edges[i, j] = (1, value)
    matched = optimal_matching(len(rows), len(refs), edges)
    return {rows[i]: (refs[j], edges[i, j][1]) for i, j in matched.items()}, {
        rows[i] for i, _ in edges
    }


def _score_table(predictions, references, kind):
    candidate = video_candidate if kind == "video" else audio_candidate
    matched, eligible_rows = _match_rows(predictions, references, candidate)
    matched_references = {target for target, _ in matched.values()}
    per_ref = [Fraction(0)] * len(references)
    details = []
    attributed = 0
    reported_references = set(matched_references)
    for i, row in enumerate(predictions):
        if i in matched:
            target, points = matched[i]
            per_ref[target] = points
            status = "matched"
        else:
            points = Fraction(0)
            target = error_target(row, references) if i not in eligible_rows else None
            if target is not None and target not in reported_references:
                reported_references.add(target)
                attributed += 1
                status = "attributed_error"
            else:
                target = None
                status = "extra"
        ref = references[target] if target is not None else None
        detail = {
            "submission_row": row["row"], "submission_id": row["id"], "status": status,
            "reference_row": ref["row"] if ref is not None else None,
            "reference_id": ref["id"] if ref is not None else None,
            "points": float(points), "points_exact": str(points),
            "movie_iou": float(iou(row["movie"], ref["movie"])) if ref is not None else None,
            "source_iou": (float(_source_iou(row, ref))
                           if ref is not None and row["file"] == ref["file"] and row["source"] else None),
            "movie_ms": row["movie"], "source_ms": row["source"],
            "format_errors": row["errors"], "label_errors": row["label_errors"],
        }
        if kind == "audio":
            detail["linked_video_submission_row"] = row["linked_video_row"]
            detail["linked_video_reference_row"] = row["linked_video_reference_row"]
            detail["association_error"] = row["association_error"]
        details.append(detail)
    unmatched = len(predictions) - len(matched)
    points = sum(per_ref, Fraction(0))
    denominator = len(references) + unmatched
    return {
        "score": float(points / denominator), "score_exact": str(points / denominator),
        "reference_items": len(references), "submitted_rows": len(predictions),
        "matched_rows": len(matched), "attributed_error_rows": attributed,
        "extra_rows": unmatched - attributed, "unmatched_rows": unmatched,
        "missing_reference_items": len(references) - len(matched_references),
        "denominator": denominator, "points_sum": float(points), "points_sum_exact": str(points),
        "reference_points": [float(x) for x in per_ref],
        "reference_points_exact": [str(x) for x in per_ref], "rows": details,
    }


def score_video(predictions, references):
    _reference_checks(references, "video")
    return _score_table(_check_row_ids(predictions), references, "video")


def _video_ids(rows, reference=False):
    identifiers = defaultdict(list)
    for i, row in enumerate(rows):
        if row["id"]:
            identifiers[row["id"]].append(i)
    if reference and (any(not row["id"] for row in rows) or any(len(v) != 1 for v in identifiers.values())):
        raise ValueError("Video reference IDs must be nonblank and unique for audio reference links")
    return identifiers


def _audio_ties(videos, audios, identifiers):
    attachments = [[] for _ in videos]
    for row in audios:
        if row["missing"] or row["errors"]:
            continue
        indices = identifiers.get(row["link"], [])
        if len(indices) == 1:
            attachments[indices[0]].append(row["key"])
    return [(not bool(items), tuple(sorted(items))) for items in attachments]


def _event_support(audio, video, picture_windows):
    source_start = max(audio["source"][0], video["source"][0])
    source_end = min(audio["source"][1], video["source"][1])
    windows = picture_windows.get(audio["id"])
    if audio["file"] != video["file"] or source_end <= source_start or not windows:
        raise ValueError(f"Audio reference {audio['id']} lacks a sound-producing picture window from the same source")
    return ((source_start, source_end), windows)


def _overlap(first, second):
    return max(0, min(first[1], second[1]) - max(first[0], second[0]))


def _covers_event(video, support):
    source, windows = support
    if _overlap(video["source"], source) < IOU_FLOOR * (source[1] - source[0]):
        return False
    overlaps = [(_overlap(video["movie"], (start, end)), (row, col))
                for start, end, row, col in windows]
    if sum(duration for duration, _ in overlaps) < IOU_FLOOR * sum(end - start for start, end, _, _ in windows):
        return False
    # A submitted position has no dwell time. Reject only if no reported
    # position is possible inside the covered part of the event.
    return any(duration and position in video["positions"] for duration, position in overlaps)


def _resolve_audio(rows, videos, identifiers, references, video_links,
                   covered_events, reference=False):
    result = []
    for row in rows:
        item = dict(row)
        indices = identifiers.get(row["link"], [])
        item.update(video_target=None, linked_video_row=None, linked_video_reference_row=None,
                    association_error=None, link_key="", covered_events=())
        if row["missing"]:
            pass
        elif len(indices) != 1:
            item["association_error"] = "Linked video ID is missing, unknown or duplicated"
            # Preserve content-based identity; identifier spelling is irrelevant.
            item["link_key"] = _key(sorted(videos[i]["key"] for i in indices))
        else:
            i = indices[0]
            item["linked_video_row"] = videos[i]["row"]
            item["link_key"] = videos[i]["key"]
            j = video_links.get(i)
            if j is None:
                item["association_error"] = "Linked video row failed to match the correct picture or cover the sound-producing window"
            elif references[j]["missing"]:
                item["association_error"] = "An audio segment with a source must link to a video segment with a source"
            else:
                item["video_target"] = references[j]["key"]
                item["linked_video_reference_row"] = references[j]["row"]
                item["covered_events"] = covered_events.get((videos[i]["key"], references[j]["key"]), ())
        if reference and item["association_error"]:
            raise ValueError(f"Invalid link in audio reference row {row['row']}: {item['association_error']}")
        item["key"] = _key([row["key"], item["video_target"], item["link_key"]])
        result.append(item)
    return result


def read_picture_windows(path=GROUND_TRUTH / WINDOWS_FILENAME):
    return json.loads(path.read_text(encoding="utf-8"))


def score(videos, audios, reference_videos, reference_audios, *, picture_windows=None):
    """Score both tables without mutating inputs or comparing private IDs."""
    _reference_checks(reference_videos, "video")
    _reference_checks(reference_audios, "audio")
    videos = _check_row_ids(videos)
    audios = _check_row_ids(audios)
    private_ids = _video_ids(reference_videos, reference=True)
    public_ids = _video_ids(videos)
    if picture_windows is None:
        picture_windows = read_picture_windows()
    reference_audio = _resolve_audio(reference_audios, reference_videos, private_ids,
                                     reference_videos, dict(enumerate(range(len(reference_videos)))), {},
                                     reference=True)
    if len({row["key"] for row in reference_audio}) != len(reference_audio):
        raise ValueError("Audio reference contains duplicate items indistinguishable by localization and link fields")
    video = _score_table(videos, reference_videos, "video")
    events_by_picture = defaultdict(dict)
    for row in reference_audio:
        if not row["missing"]:
            picture = reference_videos[private_ids[row["link"]][0]]
            events_by_picture[picture["key"]][row["id"]] = _event_support(row, picture, picture_windows)
    covered_events = {}

    def picture_candidate(prediction, reference):
        events = events_by_picture.get(reference["key"])
        if not events:
            return video_location_candidate(prediction, reference)
        points = _picture_interval_points(prediction, reference)
        if points is None:
            return None
        covered = frozenset(event for event, support in events.items() if _covers_event(prediction, support))
        if covered:
            covered_events[prediction["key"], reference["key"]] = covered
            return points
        return None

    picture_locations, _ = _match_rows(videos, reference_videos, picture_candidate,
                                       _audio_ties(videos, audios, public_ids))
    video_links = {i: target for i, (target, _) in picture_locations.items()}
    audio_rows = _resolve_audio(audios, videos, public_ids, reference_videos, video_links, covered_events)
    audio = _score_table(audio_rows, reference_audio, "audio")
    video_score = Fraction(video["score_exact"])
    audio_score = Fraction(audio["score_exact"])
    total = Fraction(7, 10) * video_score + Fraction(3, 10) * audio_score
    return {"score": float(total), "score_exact": str(total),
            "weights": {"video": 0.7, "audio": 0.3}, "video": video, "audio": audio}


def _submission(path, kind):
    try:
        return read_csv(path, kind), None
    except (OSError, UnicodeError, ValueError, csv.Error) as error:
        return [], str(error)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--reference-video", type=Path, default=GROUND_TRUTH / "reference_video.csv")
    parser.add_argument("--reference-audio", type=Path, default=GROUND_TRUTH / "reference_audio.csv")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    # Reference errors are evaluation errors; do not turn them into a model zero.
    try:
        reference_video = read_csv(args.reference_video, "video", True)
        reference_audio = read_csv(args.reference_audio, "audio", True)
        video, video_error = _submission(args.video, "video")
        audio, audio_error = _submission(args.audio, "audio")
        windows = read_picture_windows(args.reference_audio.with_name(WINDOWS_FILENAME))
        result = score(video, audio, reference_video, reference_audio, picture_windows=windows)
        if (video_error is not None or audio_error is not None
                or not args.video.is_file() or not args.audio.is_file()):
            result.update(score=float(HARD_GATE_FAILURE_SCORE), score_exact=str(HARD_GATE_FAILURE_SCORE))
    except (OSError, UnicodeError, ValueError, csv.Error) as error:
        parser.exit(2, f"Reference error: {error}\n")
    for kind, error in (("video", video_error), ("audio", audio_error)):
        if error:
            result[kind]["submission_error"] = error
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary = {key: result[key] for key in ("score", "score_exact", "weights")}
    for kind in ("video", "audio"):
        summary[kind] = {k: v for k, v in result[kind].items()
                         if k not in {"rows", "reference_points", "reference_points_exact"}}
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

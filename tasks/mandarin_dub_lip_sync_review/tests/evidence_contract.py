"""Public source limits and bounded neighboring audiovisual context."""
import math

CONTEXT_SECONDS = 0.5


def validate_evidence(evidence, segment, source_duration, frame_count, frame_rate=30):
    first, last = evidence["visual_frames"]
    start, end = evidence["audio_seconds"]
    context_frames = round(CONTEXT_SECONDS * frame_rate)
    return (
        type(first) is int and type(last) is int
        and 0 <= first < last <= frame_count
        and last - first >= 2
        and segment["first_frame"] - context_frames <= first
        and last <= segment["end_frame_exclusive"] + context_frames
        and min(last, segment["end_frame_exclusive"]) > max(first, segment["first_frame"])
        and all(type(x) in (int, float) and math.isfinite(x) for x in (start, end))
        and 0 <= start < end <= source_duration + 1e-6
        and segment["start_s"] - CONTEXT_SECONDS - 1e-6 <= start
        and end <= segment["end_s"] + CONTEXT_SECONDS + 1e-6
        and min(end, segment["end_s"]) > max(start, segment["start_s"])
        and bool(evidence["visual_observation"].strip())
        and bool(evidence["audio_observation"].strip())
    )

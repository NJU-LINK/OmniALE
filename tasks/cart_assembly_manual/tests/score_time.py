"""Deterministic interval checks after time-blind event/row assignment.

All inputs use seconds from the original video. This module neither assigns
rows to events nor changes any submitted interval or reference boundary.
"""
from math import isfinite


def reference_segments(reference):
    segments = reference.get('segments', [reference])
    previous_end = 0
    for segment in segments:
        start, end = segment['start'], segment['end']
        assert all(type(x) in (int, float) and isfinite(x) for x in (start, end))
        assert previous_end <= start < end
        previous_end = end
    assert segments
    return segments


def evaluate_interval(start, end, reference):
    assert all(type(x) in (int, float) and isfinite(x) for x in (start, end))
    segments = reference_segments(reference)
    width = end - start
    valid = 0 <= start < end
    intersection = sum(max(0, min(end, segment['end']) - max(start, segment['start']))
                       for segment in segments) if valid else 0
    reference_width = sum(segment['end'] - segment['start'] for segment in segments)
    union = width + reference_width - intersection if valid else 0
    tiou = intersection / union if valid else 0
    tiou_pass = valid and tiou >= 0.5 - 1e-12
    return {'intersection': intersection, 'union': union, 'tiou': tiou,
            'width': width, 'threshold': 0.5, 'tiouPass': tiou_pass,
            'pass': tiou_pass}


def evaluate_intervals(intervals, reference):
    """Score the union of reported intervals against one reference option."""
    merged = []
    for start, end in sorted(intervals):
        if not merged or start > merged[-1][1]:
            merged.append((start, end))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
    lengths = [evaluate_interval(start, end, reference) for start, end in merged]
    intersection = sum(row['intersection'] for row in lengths)
    reference_width = sum(segment['end'] - segment['start'] for segment in reference_segments(reference))
    union = sum(row['width'] for row in lengths) + reference_width - intersection
    tiou = intersection / union
    return {'tiou': tiou, 'tiouPass': tiou >= 0.5 - 1e-12}

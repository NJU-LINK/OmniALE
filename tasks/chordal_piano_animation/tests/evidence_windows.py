"""Shared original-speed window schedule for render, media and scoring."""
from math import ceil


def windows(duration, seconds):
    for index in range(ceil(duration / seconds - 1e-9)):
        start = index * seconds
        yield index, start, min(seconds, duration - start)


def sample_times(start, length, window, per_window):
    count = max(1, ceil(length * per_window / window - 1e-9))
    return [start + (index + .5) * length / count for index in range(count)]

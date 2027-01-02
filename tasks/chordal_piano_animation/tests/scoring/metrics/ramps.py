"""Bounded linear scoring curves."""
import math


def ramp(value, start, end):
    return min(1., max(0., (value - start) / (end - start)))


def ramp_down(value, start, end):
    return ramp(value, end, start)


def mean(values, *, empty=0.):
    values = list(values)
    return math.fsum(values) / len(values) if values else empty

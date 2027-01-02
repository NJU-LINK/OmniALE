"""Contact checks in world metres, evaluated at integer frames."""

import numpy as np

LIMIT = 0.001
EVENTS = (
    "left_ground",
    "right_ground",
    "barrier",
    "robot_stand",
    "crate_stand",
    "boundary",
    "grip_handle",
    "first_impact",
    "rebound",
    "settling",
)
GRID = np.array([(i, j, 16 - i - j) for i in range(17) for j in range(17 - i)]) / 16


def impact(frame):
    return min(zip((162, 178, 190), EVENTS[-3:]), key=lambda item: abs(frame - item[0]))[1]


def summarize(rows):
    frames = {name: [] for name in EVENTS}
    for row in rows:
        for name in set(row["penetrations"]):
            frames[name].append(row["frame"])
    return max(0.0, 10.0 - 2.5 * sum(bool(v) for v in frames.values())), frames


def inside(surface, p):
    # Odd crossings along at least two rays avoid dependence on face winding.
    votes = 0
    for direction in ((1, 0.231, 0.417), (-0.318, 1, 0.263), (0.178, -0.361, 1)):
        start = p
        odd = False
        for _ in range(128):
            point = surface.ray_cast(start, direction)[0]
            if point is None:
                votes += int(odd)
                break
            odd = not odd
            start = tuple(point[i] + 0.000001 * direction[i] for i in range(3))
    return votes >= 2


def penetrates_hand(v, t, parts, tree):
    hand = None
    for c, ct in parts:
        lo, hi = c.min(0) + LIMIT, c.max(0) - LIMIT
        if (v.max(0) <= lo).any() or (v.min(0) >= hi).any():
            continue
        surface = tree(c, ct)

        def check(points, lo=lo, hi=hi, surface=surface):
            for p in points[((points > lo) & (points < hi)).all(1)]:
                if surface.find_nearest(p)[3] > LIMIT and inside(surface, p):
                    return True
            return False

        if check(v):
            return True
        if not len(t):
            continue
        if hand is None:
            hand = tree(v, t)
        indices = sorted({i for i, _ in hand.overlap(surface)})
        for i in indices:
            if check(GRID @ v[t[i]]):
                return True
    return False

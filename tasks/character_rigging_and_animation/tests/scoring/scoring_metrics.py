"""Case metrics with explicit matching and separate content/replay decisions."""
from bisect import bisect_right
import math


def error_score(error, tolerance, zero):
    if not 0 <= tolerance < zero:
        raise ValueError('invalid error tolerance')
    return max(0.0, min(1.0, (zero - error) / (zero - tolerance)))


def match_cuts(expected, actual, tolerance, zero):
    """Maximum-credit ordered one-to-one alignment; extras share the denominator."""
    expected, actual = sorted(expected), sorted(actual)
    if any(not math.isfinite(t) for t in expected + actual):
        raise ValueError('non-finite cut time')
    n, m = len(expected), len(actual)
    values = [[0.0] * (m + 1) for _ in range(n + 1)]
    choices = {}
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            credit = error_score(abs(expected[i-1] - actual[j-1]), tolerance, zero)
            options = [(values[i-1][j], 'missing'), (values[i][j-1], 'extra')]
            if credit > 0:
                options.append((values[i-1][j-1] + credit, 'match'))
            values[i][j], choices[i, j] = max(options, key=lambda pair: pair[0])
    i, j, pairs = n, m, []
    while i and j:
        choice = choices[i, j]
        if choice == 'match':
            pairs.append({'expected_index': i-1, 'actual_index': j-1,
                          'expected_t': expected[i-1], 'actual_t': actual[j-1],
                          'error_seconds': abs(expected[i-1] - actual[j-1]),
                          'fraction': error_score(abs(expected[i-1] - actual[j-1]), tolerance, zero)})
            i -= 1
            j -= 1
        elif choice == 'missing':
            i -= 1
        else:
            j -= 1
    pairs.reverse()
    matched_expected = {p['expected_index'] for p in pairs}
    matched_actual = {p['actual_index'] for p in pairs}
    return {'fraction': values[n][m] / max(n, m) if max(n, m) else 1.0,
            'matches': pairs, 'missing': [t for k, t in enumerate(expected) if k not in matched_expected],
            'extra': [t for k, t in enumerate(actual) if k not in matched_actual],
            'denominator': max(n, m), 'method': 'ordered_one_to_one_max_credit'}


def camera_cuts(timeline):
    """Camera identity alone is not evidence of a changed view."""
    if not timeline:
        raise ValueError('frame-level camera timeline missing; rerun extraction')
    cuts, equivalent_switches = [], []
    previous = timeline[0]['camera']
    for row in timeline[1:]:
        if 'view_discontinuity' in row:
            if row['view_discontinuity']:
                cuts.append(row['t'])
            elif row['camera'] != previous:
                equivalent_switches.append(row['t'])
        elif row['camera'] != previous:
            if 'view_changed' not in row:
                raise ValueError('camera switch has no independently measured view comparison')
            (cuts if row['view_changed'] else equivalent_switches).append(row['t'])
        previous = row['camera']
    return cuts, equivalent_switches


def foreground_sample(target, time):
    """The foreground passage ends at the first cut, never in the next shot."""
    start, end = target['foreground_window_seconds']
    if not 0 <= start < end <= min(target['shot_boundaries_source_seconds']):
        raise ValueError('Foreground evidence window crosses a shot boundary')
    return start < time < end


def view_discontinuity(current, left_far, left_near, minimum=1e-5, persistence=.5):
    """A true left limit jump persists as the sampling step shrinks 10x.

    Matrix distances are diagnostic tolerances, not camera motion-speed limits.
    Smooth fast pans shrink with the sampling step; constant-key/driver jumps do not.
    """
    import numpy as np
    arrays = [np.asarray(x, dtype=float) for x in (current, left_far, left_near)]
    if any(x.shape != (4, 4) or not np.isfinite(x).all() for x in arrays):
        raise ValueError('finite 4x4 camera matrices required')
    far, near = (float(np.linalg.norm(arrays[0] - x)) for x in arrays[1:])
    return {'view_discontinuity': bool(near > minimum and near >= persistence * far),
            'near_delta': near, 'far_delta': far, 'minimum_delta': minimum,
            'persistence_ratio': persistence}


def trajectory_diagnostics(target, rows):
    """Measure existing same-shot point displacement; do not invent dense truth."""
    output = []
    cuts = sorted(target['shot_boundaries_source_seconds'])
    for actor, key in [('Koro', 'koro'), ('Oti', 'oti')]:
        states = sorted(target[key], key=lambda row: row['source_t'])
        for left, right in zip(states, states[1:]):
            t0, t1 = left['source_t'], right['source_t']
            if bisect_right(cuts, t0) != bisect_right(cuts, t1):
                continue
            for name in sorted(left['points'].keys() & right['points'].keys()):
                p0 = rows[round(t0, 7)]['actors'][actor]['points'].get(name)
                p1 = rows[round(t1, 7)]['actors'][actor]['points'].get(name)
                if p0 is None or p1 is None:
                    continue
                desired = [right['points'][name][k] - left['points'][name][k] for k in range(2)]
                actual = [p1[k] - p0[k] for k in range(2)]
                output.append({'actor': actor, 'point': name, 'start_t': t0, 'end_t': t1,
                               'expected_displacement': desired, 'actual_displacement': actual,
                               'displacement_error_pixels': math.dist(desired, actual),
                               'in_front_of_camera': p0[2] > 0 and p1[2] > 0})
    return {'used_for_score': False, 'status': 'diagnostic_only_no_dense_reference',
            'scope': 'displacement between existing annotations in the same shot; no dense or 3D truth',
            'measurements': output}


"""Coverage and temporal evidence; never invent dense reference truth or judge grades."""
from bisect import bisect_right
import math


def visual_diagnostics(target, measurements, face_details):
    """Expose when/where movement happened instead of just its global amplitude."""
    cuts = sorted(target['shot_boundaries_source_seconds'])
    intervals = []
    dense = measurements['diagnostic']
    for actor, key in [('Koro', 'koro'), ('Oti', 'oti')]:
        states = sorted(target[key], key=lambda x: x['source_t'])
        for start, end in zip(states, states[1:]):
            t0, t1 = start['source_t'], end['source_t']
            if bisect_right(cuts, t0) != bisect_right(cuts, t1):
                continue
            for name in sorted(start['points'].keys() & end['points'].keys()):
                rows = [row for row in dense if t0 <= row['t'] <= t1]
                if any(name not in row['actors'][actor]['points'] for row in rows):
                    continue
                positions = [row['actors'][actor]['points'][name][:2] for row in rows]
                if len(positions) < 2:
                    continue
                delta = [end['points'][name][i] - start['points'][name][i] for i in range(2)]
                length = math.hypot(*delta)
                projections = [sum((p[i]-positions[0][i])*delta[i] for i in range(2))/length
                               for p in positions] if length else []
                intervals.append({'actor': actor, 'point': name, 'start': t0, 'end': t1,
                    'times': [r['t'] for r in rows], 'positions': positions,
                    'reference_endpoint_displacement': delta,
                    'travel_pixels': sum(math.dist(a,b) for a,b in zip(positions,positions[1:])),
                    'progress_along_reference_endpoint_direction': projections,
                    'scope': 'observed path only; no assumption that reference motion is linear or monotone'})
    opening = []
    for actor, key in [('Koro', 'koro'), ('Oti', 'oti')]:
        values = {row['source_t']: row for row in face_details
                  if row['actor'] == actor and 'opening' in row}
        states = sorted(target[key], key=lambda x: x['source_t'])
        for left, right in zip(states, states[1:]):
            a, b = left['source_t'], right['source_t']
            if bisect_right(cuts,a) != bisect_right(cuts,b): continue
            if a not in values or b not in values: continue
            if any(values[t]['opening'] is None for t in (a,b)): continue
            expected = right['opening'] - left['opening']
            actual = values[b]['opening'] - values[a]['opening']
            opening.append({'actor': actor, 'start': a, 'end': b,
                            'reference_change': expected, 'actual_change': actual,
                            'change_error': abs(expected-actual)})
    return {'used_for_score': False, 'status': 'diagnostic_only_no_dense_reference',
            'body_paths': intervals, 'eye_opening_transitions': opening,
            'warning': 'Variation is not evidence of correct performance; no semantic score inferred.'}

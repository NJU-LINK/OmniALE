"""Reference-anchored, one-to-one credit for a visible, physically played note."""
from .geometry import presented
from settings import RUBRIC
from .symbolic import event_matches, prf


RULE = RUBRIC["layer1"]["key_contact"]

def animation_events(reference, observed, presentation, timing_bound=True, geometry_available=True, *, performed_cycles, fps=RULE['sample_fps']):
    pairs = dict(event_matches(reference, observed)) if timing_bound else {}
    used = set(pairs.values())
    rows = []
    for index, note in enumerate(reference):
        j = pairs.get(index)
        reasons = []
        row = dict(reference_index=index, pitch=note['pitch'], onset=note['onset'], observed_index=j)
        if j is None:
            if not timing_bound:
                reasons.append('unbound_timeline')
            elif not geometry_available:
                reasons.append('missing_geometry')
            else:
                reasons.append('no_matching_key_press')
        else:
            event = observed[j]
            near = sorted(presentation,key=lambda frame:abs(frame['time']-event['onset']))[:RULE['visibility_frame_count']]
            row['presentation_frames'] = [dict(frame=f.get('frame'),time=f['time'],
                source=f.get('evidence','independent_render'),anchors=f.get('bounding_frames',[])) for f in near]
            shown = presented(near, event['onset'], event['pitch'])
            hands = presented(near, event['onset'], None)
            checks = {'key_not_visible': shown, 'hands_not_visible': hands,
                      'no_attack_contact': event['attack_contact'], 'insufficient_hold_contact': event['contact_coverage'] >= RULE['minimum_hold_coverage'],
                      'deep_penetration': not event['penetration'],
                      'excessive_key_depression': event.get('max_depression_m', 0.) <= RULE['max_depression_m'],
                      'key_pivot_drift': event.get('max_pivot_drift_m', 0.) <= RULE['max_key_pivot_drift_m'],
                      'key_lateral_drift': event.get('max_lateral_drift_m', 0.) <= RULE['max_key_lateral_drift_m']}
            ref_hold = note['offset'] - note['onset']
            if ref_hold > RULE['reference_hold_exempt_seconds'] + 1e-9:
                minimum = min(RULE['reference_hold_cap_seconds'], RULE['reference_hold_min_ratio'] * ref_hold)
                checks['staccato_hold_too_short'] = event['offset'] - event['onset'] + 1/fps + 1e-9 >= minimum
            cycle = performed_cycles.get(j)
            if cycle is None:
                reasons.append('no_matching_performance_note')
            else:
                checks.update(key_hold_too_short=cycle['key_hold_pass'],
                              missing_or_mistimed_key_release=cycle['key_release_pass'])
            reasons.extend(reason for reason, passes in checks.items() if not passes)
            row.update(key_visible=shown, onset_error_seconds=event['onset']-note['onset'], contact_coverage=event['contact_coverage'])
        row.update(passed=not reasons, reasons=reasons)
        rows.append(row)
    result = prf(sum(r['passed'] for r in rows), len(reference), len(observed))
    result.update(events=rows, unmatched_observed_indices=[j for j in range(len(observed)) if j not in used],
                  denominator_source='reference recording notes + every observed physical press')
    return result

"""Validate and measure source-bound, fixed-window audio event annotations."""
import hashlib
import json
import math
import re
import unicodedata

import jsonschema


def validate(payload, schema, start, end):
    jsonschema.validate(payload, schema)
    for i, event in enumerate(payload['events'], 1):
        seconds = event['seconds']
        if not all(math.isfinite(t) for t in seconds):
            raise jsonschema.ValidationError(f'Event {i} has a non-finite timestamp.')
        if not start <= seconds[0] < end or len(seconds) == 2 and not seconds[0] < seconds[1] <= end:
            raise jsonschema.ValidationError(f'Event {i} must be a point or a positive interval in [{start}, {end}).')
        if (event['certainty'] == 'unknown') != (event['source'] == 'unknown'):
            raise jsonschema.ValidationError(f'Event {i} must use source and certainty unknown together.')
    return payload['events']


def read_candidate(path):
    # Only submission syntax errors are local. IO errors and missing organizer
    # data must reach the host as evaluation failures.
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (ValueError, RecursionError):
        return None


def candidate_events(payload, schema, start, end):
    """Preserve submission indices and false positives, including invalid rows."""
    rules = schema['properties']['events']
    if (not isinstance(payload, dict) or set(payload) != {'events'}
            or not isinstance(payload['events'], list)
            or len(payload['events']) > rules['maxItems']):
        return [], [{'reason': 'missing_invalid_or_oversize_log'}]
    validator = jsonschema.validators.validator_for(schema)(rules['items'])
    events, issues, seen = [], [], set()
    for index, event in enumerate(payload['events'], 1):
        reason = None
        if not validator.is_valid(event):
            reason = 'invalid_fields'
        else:
            seconds = event['seconds']
            key = tuple((k, tuple(seconds) if k == 'seconds' else event[k]) for k in sorted(event))
            if (not all(math.isfinite(t) for t in seconds) or not start <= seconds[0] < end
                    or len(seconds) == 2 and not seconds[0] < seconds[1] <= end):
                reason = 'invalid_time'
            elif key in seen:
                reason = 'duplicate'
            elif (event['certainty'] == 'unknown') != (event['source'] == 'unknown'):
                reason = 'inconsistent_unknown'
            seen.add(key)
        if reason:
            issues.append({'event': index, 'reason': reason})
        events.append(event if reason in (None, 'inconsistent_unknown') else None)
    return events, issues


def name(value):
    value = unicodedata.normalize('NFKC', value).casefold()
    return re.sub(r'[\W_]+', '', value)


def timing(candidate, reference, settings):
    if candidate is None:
        return None
    a, b = candidate['seconds'], reference['seconds']
    if len(a) != len(b) or candidate['event_type'] != reference['event_type']:
        return None
    if len(a) == 1:
        error = abs(a[0] - b[0])
        if error <= settings['match_point_s']:
            return error <= settings['timing_point_s'], 1 / (1 + error)
        return None
    intersection = max(0, min(a[1], b[1]) - max(a[0], b[0]))
    union = max(a[1], b[1]) - min(a[0], b[0])
    iou = intersection / union
    if iou >= settings['match_interval_iou']:
        return iou >= settings['timing_interval_iou'], iou
    return None


def timed_pairs(events, references, settings):
    return {(p, g): hit for p, event in enumerate(events) for g, ref in enumerate(references)
            if (hit := timing(event, ref, settings)) is not None}


def measure(events, references, settings, *, adjudicated=None):
    """Maximize matches then awarded timing/attribution and use timing to break ties."""
    from scipy.optimize import linear_sum_assignment
    import numpy as np

    eligible = {}
    cap = min(len(events), len(references))
    weights = settings['points']
    matrix = np.zeros((len(events), len(references)))
    count_bonus = 1 + cap * (weights['timing'] + weights['attribution'] + 1)
    for (p, g), (precise, closeness) in timed_pairs(events, references, settings).items():
        event, ref = events[p], references[g]
        if adjudicated is None:
            aliases = [ref['source'], *ref.get('source_aliases', [])]
            source_ok = name(event['source']) in {name(s) for s in aliases}
        else:
            if (p, g) not in adjudicated:
                continue
            source_ok = adjudicated[p, g]
            if (event['source'] == 'unknown' or ref['source'] == 'unknown'):
                source_ok = event['source'] == ref['source'] == 'unknown'
        if 'certainty' in event and (event['certainty'] == 'unknown') != (event['source'] == 'unknown'):
            source_ok = False  # A semantic match cannot repair contradictory attribution.
        eligible[p, g] = precise, source_ok
        matrix[p, g] = (count_bonus + weights['timing'] * precise
                        + weights['attribution'] * source_ok + closeness / (cap + 1))
    assigned_p, assigned_g = linear_sum_assignment(matrix, maximize=True)
    matched = [(int(p), int(g)) for p, g in zip(assigned_p, assigned_g) if (p, g) in eligible]
    hits = len(matched)
    precision = hits / len(events) if events else float(not references)
    recall = hits / len(references) if references else float(not events)
    f1 = 2 * hits / (len(events) + len(references)) if events or references else 1.0
    normalizer = max(len(events), len(references), 1)
    timing_hits = sum(eligible[p, g][0] for p, g in matched)
    source_hits = sum(eligible[p, g][1] for p, g in matched)
    all_empty = not events and not references
    return dict(
        predicted=len(events), reference=len(references), matched=hits,
        precision=precision, recall=recall, f1=f1,
        timing_hits=timing_hits, attribution_hits=source_hits,
        points=weights['detection_f1'] * f1 + weights['timing'] * (1 if all_empty else timing_hits / normalizer)
        + weights['attribution'] * (1 if all_empty else source_hits / normalizer),
    )


def evaluate(payload, schema, source, truth_path, settings, provisional=None):
    start, end = settings['window_s']
    events, issues = candidate_events(payload, schema, start, end)
    if not source.is_file():
        return dict(state='missing_source', predicted=len(events))
    path = truth_path if truth_path.is_file() else provisional
    if path is None or not path.is_file():
        return dict(state='missing_reviewed_truth', predicted=len(events))
    truth = json.loads(path.read_text(encoding='utf-8-sig'))
    with source.open('rb') as stream:
        source_sha = hashlib.file_digest(stream, 'sha256').hexdigest()
    if truth['source_sha256'] != source_sha or truth['window_s'] != [start, end]:
        raise RuntimeError('The audio reference does not match this source and window.')
    official = path == truth_path and truth['status'] == 'reviewed'
    required_fields = schema['properties']['events']['items']['required']
    references = truth['events']
    try:
        validate({'events': [{k: row[k] for k in required_fields} for row in references]}, schema, start, end)
    except jsonschema.ValidationError as exc:
        raise RuntimeError('Invalid organizer audio reference') from exc
    if not references:
        raise RuntimeError('Empty organizer audio reference')
    return dict(state='measured' if official else 'provisional_calibration', validation_issues=issues,
                **measure(events, references, settings))

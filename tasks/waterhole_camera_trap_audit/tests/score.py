#!/usr/bin/env python3
"""Score the event audit and query results against the private reference."""

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path


EVENT_KEYS = {'event_id', 'individual_counts', 'individual_clip_groups', 'observations', 'clip_observations'}
CLIP_KEYS = {'clip_id', 'peak_counts', 'visible_spans', 'bellowing_taxa'}
QUERY_KEYS = {'query_id', 'answerable', 'matches'}
MATCH_KEYS = {'event_id', 'evidence'}
EVIDENCE_KEYS = {'clip_id', 'start_sec', 'end_sec'}
SIGHTING_KEYS = {'first_sec', 'last_sec'}
CLOCK_KEYS = {'clip_a', 'clip_b', 'offset_sec', 'peak_deer_a', 'peak_deer_b',
              'caller_confirmed_a', 'caller_confirmed_b'}
FRAME_KEYS = {'clip_id', 'frame', 'points'}



def records_by_id(records, key, known):
    groups = defaultdict(list)
    extra = 0
    for record in records:
        value = record.get(key) if isinstance(record, dict) else None
        if not isinstance(value, str) or value not in known:
            extra += 1
        else:
            groups[value].append(record)
    return groups, extra


def in_order_ids(submitted, expected):
    """Keep a longest subsequence, preferring earlier issued IDs on ties."""
    ranks = {record_id: rank for rank, record_id in enumerate(expected)}
    paths = []
    for record_id in submitted:
        rank = ranks[record_id]
        prefix = min((path for path in paths if path[-1] < rank),
                     key=lambda path: (-len(path), path), default=())
        paths.append((*prefix, rank))
    best = min(paths, key=lambda path: (-len(path), path), default=())
    return {expected[rank] for rank in best}


def score_record_order(groups, expected, unknown, content_correct):
    kept = in_order_ids(content_correct, list(expected))
    missing = [record_id for record_id in expected if record_id not in groups]
    duplicates = [record_id for record_id in expected if len(groups.get(record_id, ())) > 1]
    misplaced = [record_id for record_id in content_correct if record_id not in kept]
    return kept, {
        'missing_ids': missing, 'duplicate_ids': duplicates, 'out_of_order_ids': misplaced,
        'unissued_records': unknown, 'in_public_order': not misplaced,
        'id_layout_valid': not (missing or duplicates or misplaced or unknown),
    }


def same_set(values, target):
    return (isinstance(values, list) and all(isinstance(value, str) for value in values)
            and len(values) == len(set(values)) and set(values) == set(target))


def valid_counts(values):
    return isinstance(values, dict) and all(type(value) is int and value > 0 for value in values.values())


def same_counts(values, target):
    return valid_counts(values) and values == target


def perfect_match(left, right, compatible):
    if len(left) != len(right):
        return False
    owners = {}

    def assign(target_index, visited):
        for index, value in enumerate(left):
            if index in visited or not compatible(value, right[target_index]):
                continue
            visited.add(index)
            if index not in owners or assign(owners[index], visited):
                owners[index] = target_index
                return True
        return False

    return all(assign(index, set()) for index in range(len(right)))


def same_clip_groups(values, target):
    if not isinstance(values, dict) or values.keys() != target.keys():
        return False
    for taxon, groups in values.items():
        if not isinstance(groups, list):
            return False
        for clips in groups:
            if (not isinstance(clips, list) or not clips
                    or not all(isinstance(clip, str) for clip in clips) or len(set(clips)) != len(clips)):
                return False
        if Counter(map(frozenset, groups)) != Counter(map(frozenset, target[taxon])):
            return False
    return True


def same_camera_groups(values, target):
    return (isinstance(values, dict) and values.keys() == target.keys()
            and all(same_clip_groups(values[camera], groups) for camera, groups in target.items()))


def valid_sighting(row, duration):
    if not isinstance(row, dict) or row.keys() != SIGHTING_KEYS:
        return False
    first, last = row['first_sec'], row['last_sec']
    return (type(first) in (int, float) and type(last) in (int, float)
            and 0 <= first <= last <= duration)


def visibility_tolerance(duration):
    return 0.5 if duration <= 3.0 else 1.0


def same_visible_spans(values, target, duration):
    if not isinstance(values, dict) or values.keys() != target.keys():
        return False

    tolerance = visibility_tolerance(duration)

    def compatible(predicted, expected):
        return all(abs(predicted[key] - expected[key]) <= tolerance + 1e-9 for key in SIGHTING_KEYS)

    for taxon, spans in values.items():
        if (not isinstance(spans, list) or not all(valid_sighting(row, duration) for row in spans)
                or not perfect_match(spans, target[taxon], compatible)):
            return False
    return True


def event_correct(record, target, durations):
    if (record.keys() != EVENT_KEYS
            or not same_counts(record['individual_counts'], target['individual_counts'])):
        return False
    if (not same_camera_groups(record['individual_clip_groups'], target['individual_clip_groups'])
            or not same_set(record['observations'], target['observations'])):
        return False
    clips = record['clip_observations']
    if not isinstance(clips, list):
        return False
    expected = {clip['clip_id']: clip for clip in target['clip_observations']}
    groups, extra = records_by_id(clips, 'clip_id', expected)
    if extra or groups.keys() != expected.keys() or any(len(rows) != 1 for rows in groups.values()):
        return False
    for clip_id, target_clip in expected.items():
        row = groups[clip_id][0]
        if (row.keys() != CLIP_KEYS or not same_counts(row['peak_counts'], target_clip['peak_counts'])
                or not same_visible_spans(row['visible_spans'], target_clip['visible_spans'], durations[clip_id])
                or not same_set(row['bellowing_taxa'], target_clip['bellowing_taxa'])):
            return False
    return True

def event_audit(groups, unissued, targets, clips):
    extra = unissued + sum(len(rows) - 1 for rows in groups.values())
    content_correct = [event for event, rows in groups.items() if len(rows) == 1
                       and event_correct(rows[0], targets[event], clips[event])]
    kept, layout = score_record_order(groups, clips, unissued, content_correct)
    correct = len(kept)
    credited = max(0, correct - unissued)
    return {'points': 70 * credited / len(targets),
            'correct': correct, 'reference': len(targets), 'extra': extra,
            'credited_after_extra_records': credited,
            **layout}


def interval(record, clips):
    if not isinstance(record, dict) or record.keys() != EVIDENCE_KEYS:
        return None
    clip_id, start, end = (record[key] for key in ('clip_id', 'start_sec', 'end_sec'))
    if not isinstance(clip_id, str) or clip_id not in clips:
        return None
    if any(type(value) not in (int, float) or (type(value) is float and not math.isfinite(value))
           for value in (start, end)):
        return None
    if not 0 <= start < end <= clips[clip_id]:
        return None
    return clip_id, start, end


def contains_witness_frame(start, end, frames):
    first, last = frames
    # Accept millisecond-rounded timestamps of the original 30 fps frames.
    submitted_first = math.ceil((start - 0.0005) * 30)
    submitted_last = math.floor((end + 0.0005) * 30)
    return max(first, submitted_first) <= min(last, submitted_last)


def overlaps(prediction, reference, tolerance, min_iou):
    if prediction is None or prediction[0] != reference['clip_id']:
        return False
    _, start, end = prediction
    left, right = reference['start_sec'], reference['end_sec']
    if end - start > reference['max_duration_sec'] + 1e-9:
        return False
    if 'before_frame' in reference and end >= reference['before_frame'] / 30:
        return False
    if 'after_frame' in reference and start <= reference['after_frame'] / 30:
        return False
    if 'witness_frame_ranges_30fps' in reference:
        # The ledger's first-to-last span can enclose empty or occluded frames.
        # Check each reviewed visible run separately, including joint witnesses.
        return any(contains_witness_frame(start, end, frames)
                   for frames in reference['witness_frame_ranges_30fps'])
    if 'witness_frames_30fps' in reference:
        # Retain the format used by the preserved pre-correction reference.
        return contains_witness_frame(start, end, reference['witness_frames_30fps'])
    if 'required_span_sec' in reference:
        first, last = reference['required_span_sec']
        return start - 0.0005 <= first <= last <= end + 0.0005
    if 'required_overlaps' in reference:
        return all(
            min(end, phase['end_sec']) - max(start, phase['start_sec']) + 1e-9 >= phase['min_overlap_sec']
            for phase in reference['required_overlaps']
        )
    intersection = min(end, right) - max(start, left)
    if intersection <= 0:
        return False
    if 'min_overlap_sec' in reference:
        return intersection + 1e-9 >= reference['min_overlap_sec']
    union = max(end, right) - min(start, left)
    return intersection / union >= min_iou or max(abs(start - left), abs(end - right)) <= tolerance


def evidence_complete(records, alternatives, clips, tolerance, min_iou, joint_check=None):
    windows = [interval(record, clips) for record in records]
    if None in windows or len(windows) != len(set(windows)):
        return False
    def compatible(window, target):
        return overlaps(window, target, tolerance, min_iou)

    return any(perfect_match(windows, answer, compatible)
               and (joint_check is None or joint_check(windows, answer))
               for answer in alternatives)


def clock_offsets_correct(records, expected, tolerance):
    if not isinstance(records, list) or len(records) != len(expected):
        return False
    remaining = {(row['clip_a'], row['clip_b']): row for row in expected}
    for row in records:
        if not isinstance(row, dict) or row.keys() != CLOCK_KEYS:
            return False
        a, b, offset = row['clip_a'], row['clip_b'], row['offset_sec']
        if not isinstance(a, str) or not isinstance(b, str) or type(offset) not in (int, float):
            return False
        target = remaining.pop((a, b), None)
        if target is None or not target['offset_sec'] - tolerance <= offset <= target['offset_sec'] + tolerance:
            return False
        for postfix in ('a', 'b'):
            for field, value_type in [('peak_deer', int), ('caller_confirmed', bool)]:
                key = f'{field}_{postfix}'
                if type(row[key]) is not value_type or row[key] != target[key]:
                    return False
    return not remaining


def shared_bellow_evidence(windows, answer, offsets, expected_offsets, event_clips):
    submitted = {clip: (start, end) for clip, start, end in windows}
    audible = {}
    for target in answer:
        clip = target['clip_id']
        start, end = submitted[clip]
        if end - start > target['max_duration_sec'] + 1e-9:
            return False
        call_start, call_end = target['bellow_span_sec']
        start, end = max(start, call_start), min(end, call_end)
        if start >= end or not any(contains_witness_frame(start, end, frames)
                                   for frames in target['peak_frames_30fps']):
            return False
        audible[clip] = start, end

    expected = {(row['clip_a'], row['clip_b']): row['offset_sec'] for row in expected_offsets}
    for row in offsets:
        a, b = row['clip_a'], row['clip_b']
        left, right = audible[a]
        start, end = audible[b]
        reported_delta = event_clips[b]['reported_start_sec'] - event_clips[a]['reported_start_sec']
        # A tolerated offset error cannot turn two different portions of the call into shared evidence.
        for correction in (row['offset_sec'], expected[a, b]):
            shift = reported_delta + correction
            if min(right, end + shift) <= max(left, start + shift) + 1e-9:
                return False
    return True


def shared_call_pairs(match, pair_targets, event_clips, offset_tolerance):
    durations = {clip_id: clip['duration_sec'] for clip_id, clip in event_clips.items()}
    windows = [interval(row, durations) for row in match['evidence']]
    if len(windows) > 2 * len(pair_targets) or None in windows or len(windows) != len(set(windows)):
        return False
    offsets = match['clock_offsets']
    if not isinstance(offsets, list) or len(offsets) != len(pair_targets):
        return False
    by_pair = {(pair['clip_a'], pair['clip_b']): pair for pair in pair_targets}
    options = []
    for offset in offsets:
        if not isinstance(offset, dict) or offset.keys() != CLOCK_KEYS:
            return False
        a, b = offset['clip_a'], offset['clip_b']
        if not isinstance(a, str) or not isinstance(b, str):
            return False
        pair = by_pair.pop((a, b), None)
        if pair is None:
            return False
        choices = set()
        for call in pair['calls']:
            expected = {**call['clock_fields'], 'clip_a': a, 'clip_b': b,
                        'offset_sec': pair['offset_sec']}
            if not clock_offsets_correct([offset], [expected], offset_tolerance):
                continue
            left, right = call['windows']
            for ia, window_a in enumerate(windows):
                if window_a[0] != a:
                    continue
                for ib, window_b in enumerate(windows):
                    if (window_b[0] == b
                            and shared_bellow_evidence([window_a, window_b], [left, right],
                                                       [offset], [expected], event_clips)):
                        choices.add(frozenset((ia, ib)))
        if not choices:
            return False
        options.append(choices)
    return covers_all_evidence(options, len(windows))


def covers_all_evidence(options, count):
    # Choose one witness per condition, accounting for every submitted interval.
    covered = {frozenset()}
    for choices in options:
        covered = {previous | choice for previous in covered for choice in choices}
    return frozenset(range(count)) in covered


def evidence_group_choices(windows, alternatives):
    """Return the submitted interval sets that certify one occurrence or finding."""
    choices = set()
    for alternative in alternatives:
        assignments = {frozenset()}
        candidates = [
            {index for index, window in enumerate(windows) if overlaps(window, target, 0, 0)}
            for target in alternative
        ]
        for indices in sorted(candidates, key=len):
            assignments = {used | {index} for used in assignments for index in indices - used}
            if not assignments:
                break
        choices.update(assignments)
    return choices


def grouped_evidence_complete(records, groups, durations):
    windows = [interval(record, durations) for record in records]
    maximum = sum(max(map(len, alternatives)) for alternatives in groups)
    if len(windows) > maximum or None in windows or len(windows) != len(set(windows)):
        return False
    choices = [evidence_group_choices(windows, alternatives) for alternatives in groups]
    return all(choices) and covers_all_evidence(choices, len(windows))


def distinct_call_pairs(match, pair_targets, durations):
    pairs = [row['clips'] for row in pair_targets]
    if not clip_pairs_correct(match['clip_pairs'], pairs):
        return False
    return grouped_evidence_complete(match['evidence'], [pair['alternatives'] for pair in pair_targets], durations)


def clip_pairs_correct(records, expected):
    if not isinstance(records, list) or len(records) != len(expected):
        return False
    remaining = set(map(tuple, expected))
    for pair in records:
        if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(clip, str) for clip in pair):
            return False
        key = tuple(pair)
        if key not in remaining:
            return False
        remaining.remove(key)
    return not remaining


def deer_frames_correct(records, evidence, expected, durations):
    if not isinstance(records, list) or len(records) != len(expected):
        return False
    groups, extra = records_by_id(records, 'clip_id', expected)
    if extra or groups.keys() != expected.keys() or any(len(rows) != 1 for rows in groups.values()):
        return False
    windows = [interval(row, durations) for row in evidence]
    if len(windows) != len(expected) or None in windows:
        return False
    intervals = {window[0]: window for window in windows}
    if intervals.keys() != expected.keys():
        return False
    for clip, calls in expected.items():
        row = groups[clip][0]
        if row.keys() != FRAME_KEYS or type(row['frame']) is not int or not isinstance(row['points'], list):
            return False
        frame = row['frame']
        _, start, end = intervals[clip]
        if not 0 <= frame < math.ceil(durations[clip] * 30):
            return False
        if not start - 0.0005 <= frame / 30 <= end + 0.0005:
            return False
        points = row['points']
        if not all(isinstance(point, list) and len(point) == 2
                   and all(type(coordinate) is int for coordinate in point) for point in points):
            return False
        def point_in_box(point, box):
            x, y = point
            left, top, right, bottom = box
            return left <= x <= right and top <= y <= bottom

        if not any(
            overlaps(intervals[clip], call['window'], 0, 0)
            and (boxes := call['peak_frame_boxes'].get(str(frame))) is not None
            and perfect_match(points, boxes, point_in_box)
            for call in calls
        ):
            return False
    return True


def query_result(row, target, issued_clips):
    maximum = target['points']
    expected = target['events']
    if row.keys() != QUERY_KEYS or type(row['answerable']) is not bool or not isinstance(row['matches'], list):
        return 0.0
    if not expected:
        return maximum if not row['answerable'] and not row['matches'] else 0.0
    if not row['answerable']:
        return 0.0
    groups, extra = records_by_id(row['matches'], 'event_id', expected)
    if extra or groups.keys() != expected.keys() or any(len(records) != 1 for records in groups.values()):
        return 0.0
    offsets = target.get('clock_offsets')
    call_pairs = target.get('clock_calls')
    distinct_calls = target.get('distinct_call_pairs')
    evidence_groups = target.get('evidence_groups')
    pair_fields = target.keys() & {'clip_pairs', 'reversed_pairs'}
    keys = MATCH_KEYS | (target.keys() & {'clock_offsets', 'deer_frames'}) | pair_fields
    if call_pairs is not None:
        keys |= {'clock_offsets'}
    if distinct_calls is not None:
        keys |= {'clip_pairs'}
    for event_id, alternatives in expected.items():
        match = groups[event_id][0]
        if match.keys() != keys or not isinstance(match['evidence'], list):
            return 0.0
        event_clips = issued_clips[event_id]
        if call_pairs is not None:
            if not shared_call_pairs(match, call_pairs[event_id], event_clips,
                                     target['offset_tolerance_sec']):
                return 0.0
            continue
        durations = {clip_id: clip['duration_sec'] for clip_id, clip in event_clips.items()}
        if distinct_calls is not None:
            if not distinct_call_pairs(match, distinct_calls[event_id], durations):
                return 0.0
            continue
        if 'deer_frames' in target:
            if not deer_frames_correct(match['deer_frames'], match['evidence'],
                                       target['deer_frames'][event_id], durations):
                return 0.0
            continue
        for field in pair_fields:
            if not clip_pairs_correct(match[field], target[field][event_id]):
                return 0.0
        if evidence_groups is not None:
            if not grouped_evidence_complete(match['evidence'], evidence_groups[event_id], durations):
                return 0.0
            continue
        joint_check = None
        if offsets is not None:
            if not clock_offsets_correct(match['clock_offsets'], offsets[event_id], target['offset_tolerance_sec']):
                return 0.0

            def joint_check(windows, answer):
                return shared_bellow_evidence(windows, answer, match['clock_offsets'], offsets[event_id], event_clips)

        if not evidence_complete(match['evidence'], alternatives, durations,
                                 target['endpoint_tolerance_sec'], target['min_tiou'], joint_check):
            return 0.0
    return maximum


def q7_visibility_conflicts(audit_groups, query_rows, target, clips):
    if len(query_rows) != 1 or query_rows[0].get('answerable') is not True:
        return []
    matches = query_rows[0].get('matches')
    if not isinstance(matches, list):
        return []
    match_groups, _ = records_by_id(matches, 'event_id', target['events'])
    conflicts = []
    for event_id, alternatives in target['events'].items():
        if len(audit_groups.get(event_id, ())) != 1 or len(match_groups.get(event_id, ())) != 1:
            continue
        clip_rows = audit_groups[event_id][0].get('clip_observations')
        evidence = match_groups[event_id][0].get('evidence')
        if not isinstance(clip_rows, list) or not isinstance(evidence, list):
            continue
        durations = clips[event_id]
        clip_groups, _ = records_by_id(clip_rows, 'clip_id', durations)
        roles = defaultdict(list)
        for row in evidence:
            submitted = interval(row, durations)
            if submitted is None:
                continue
            matching_roles = {
                'before' if 'before_frame' in window else 'after' if 'after_frame' in window else 'joint'
                for alternative in alternatives for window in alternative
                if overlaps(submitted, window, target['endpoint_tolerance_sec'], target['min_tiou'])
            }
            if len(matching_roles) == 1:
                roles[submitted[0], matching_roles.pop()].append(submitted)

        for (clip_id, role), windows in roles.items():
            rows = clip_groups.get(clip_id, ())
            if role == 'joint' or len(windows) != 1 or len(rows) != 1:
                continue
            visible = rows[0].get('visible_spans')
            deer = visible.get('deer') if isinstance(visible, dict) else None
            duration = durations[clip_id]
            if (not isinstance(deer, list) or len(deer) != 2
                    or not all(valid_sighting(row, duration) for row in deer)):
                continue
            _, start, end = windows[0]
            # The extreme endpoints give the most favorable assignment of the two unnamed deer.
            if role == 'before':
                time = max(row['first_sec'] for row in deer)
                difference = end - time
                field = 'later_deer_first_sec'
            else:
                time = min(row['last_sec'] for row in deer)
                difference = time - start
                field = 'earlier_deer_last_sec'
            tolerance = visibility_tolerance(duration)
            if difference > tolerance + 1e-9:
                conflicts.append({
                    'query_id': 'Q7', 'event_id': event_id, 'clip_id': clip_id,
                    'ledger_field': field, 'ledger_time_sec': time,
                    'evidence_start_sec': start, 'evidence_end_sec': end,
                    'difference_sec': round(difference, 6), 'tolerance_sec': tolerance,
                })
    return conflicts


def score(audit_records, query_records, manifest, reference):
    pending = [row['event_id'] for row in reference['event_audit'] if not valid_counts(row.get('individual_counts'))]
    if pending:
        raise ValueError(f'Exact individual counts are missing from the reference: {", ".join(pending)}')
    issued_clips = {event['event_id']: {c['clip_id']: c for c in event['clips']}
                    for event in manifest['events']}
    clips = {event: {cid: clip['duration_sec'] for cid, clip in event_clips.items()}
             for event, event_clips in issued_clips.items()}
    queries = {r['query_id']: r for r in reference['queries']}
    audit_groups, audit_extra = records_by_id(audit_records if isinstance(audit_records, list) else [],
                                             'event_id', clips)
    audit = event_audit(audit_groups, audit_extra,
                        {r['event_id']: r for r in reference['event_audit']}, clips)
    groups, query_extra = records_by_id(query_records if isinstance(query_records, list) else [],
                                        'query_id', queries)
    candidates = {qid: query_result(records[0], queries[qid], issued_clips)
                  for qid, records in groups.items() if len(records) == 1}
    content_correct = [qid for qid, points in candidates.items() if points > 0]
    kept, layout = score_record_order(groups, queries, query_extra, content_correct)
    results = {qid: candidates[qid] if qid in kept else 0.0 for qid in queries}
    correct_queries = sum(points == queries[qid]['points'] for qid, points in results.items())
    points_per_query = sum(query['points'] for query in queries.values()) / len(queries)
    query_points = max(0.0, sum(results.values()) - points_per_query * query_extra)
    conflicts = q7_visibility_conflicts(audit_groups, groups['Q7'], queries['Q7'], clips) if 'Q7' in groups else []
    return {'total': audit['points'] + query_points,
            'event_audit': audit,
            'queries': {'points': query_points, 'correct': correct_queries, 'by_query': results,
                        'extra_records': query_extra, **layout},
            'cross_table_conflicts': conflicts}


def reject_non_json_constant(value):
    raise ValueError(f'Invalid JSON constant: {value}')


def parse_integer(token):
    try:
        return int(token)
    except ValueError:
        # An integer beyond Python's digit limit exceeds every task field.
        return None


def parse_float(token):
    value = float(token)
    if value == 0 and any(digit in '123456789' for digit in token.lower().partition('e')[0]):
        return math.nextafter(value, -1 if token.startswith('-') else 1)
    return value


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'), parse_int=parse_integer, parse_float=parse_float,
                      parse_constant=reject_non_json_constant)


def read_submission(path):
    try:
        return read_json(path)
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return None


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('event_audit', type=Path)
    parser.add_argument('query_results', type=Path)
    parser.add_argument('--manifest', type=Path, default=root / 'environment' / 'materials' / 'manifest.json')
    parser.add_argument('--reference', type=Path, default=root / 'tests' / 'ground_truth' / 'reference.json')
    args = parser.parse_args()
    audit_records = read_submission(args.event_audit)
    query_records = read_submission(args.query_results)
    if not isinstance(audit_records, list) or not isinstance(query_records, list):
        audit_records, query_records = [], []
    try:
        result = score(audit_records, query_records, read_json(args.manifest), read_json(args.reference))
    except ValueError as error:
        parser.exit(1, f'{error}\n')
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()

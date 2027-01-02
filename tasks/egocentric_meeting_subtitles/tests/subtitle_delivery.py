"""Validate speech-to-display links without confusing their two time spans."""
from collections import Counter
import math
import re


def scoreable_cues(ass, srt, boundaries, issues):
    duration = boundaries['duration']
    cuts = boundaries['block_starts']
    ass_ok = []
    srt_ok = []
    counts = Counter(row['cue_id'] for row in srt)
    latest_end = -1
    for row in ass:
        if in_sequence(row['start'], row['end'], duration, cuts):
            ass_ok.append(row)
        else:
            issues['ass'].append(f'ASS {row["cue_id"]}: outside timeline or crosses an edit boundary')
    for row in sorted(srt, key=lambda row: (row['start'], row['end'])):
        identifier = row['cue_id']
        if not in_sequence(row['start'], row['end'], duration, cuts):
            issues['srt'].append(f'SRT {identifier}: outside timeline or crosses an edit boundary')
        elif counts[identifier] > 1:
            issues['srt'].append(f'SRT {identifier}: duplicate cue ID')
        elif row['start'] < latest_end:
            issues['srt'].append(f'SRT {identifier}: overlaps an earlier valid cue')
        else:
            srt_ok.append(row)
            latest_end = row['end']
    return ass_ok, srt_ok


def in_sequence(start, end, duration, cuts):
    return (type(start) in (int, float) and type(end) in (int, float)
            and 0 <= start < end <= duration+.001
            and not any(start+.001 < cut < end-.001 for cut in cuts))


def validate_alignment(manifest, ass, srt, boundaries, issues=None, event_validator=None):
    duration = boundaries['duration']
    cuts = boundaries['block_starts']

    def record(error):
        if issues is None:
            raise ValueError(error)
        issues.append(error)

    def overlaps(a, b):
        return min(a['end'], b['end']) > max(a['start'], b['start'])

    if issues is None:
        for fmt, rows in (('ASS', ass), ('SRT', srt)):
            for index, row in enumerate(rows, 1):
                if not in_sequence(row['start'], row['end'], duration, cuts):
                    raise ValueError(f'{fmt} {index}: outside timeline or crosses an edit boundary')
    ass_ids = {row.get('cue_id', str(i)): row for i, row in enumerate(ass, 1)}
    srt_ids = {row['cue_id']: row for row in srt}
    events = manifest['events']
    if not events:
        raise ValueError('No aligned events')

    def validate_event(event, label):
        start, end = event['start'], event['end']
        speaker = event['speaker_id']
        if speaker not in {'A', 'B', 'C', 'D'} or not in_sequence(start, end, duration, cuts):
            raise ValueError(f'{label}: invalid speaker or speech interval {start}-{end}')
        ids = event['utterance_ids']
        if not ids or any(not isinstance(key, str) or not re.fullmatch(r'U\d+', key) for key in ids) or len(set(ids)) != len(ids):
            raise ValueError(f'{label}: invalid or repeated utterance ID')
        linked_ass = []
        for key, cues in (('ass_event_ids', ass_ids), ('srt_cue_ids', srt_ids)):
            links = event[key]
            if not links or len(set(links)) != len(links):
                raise ValueError(f'{label}: empty or duplicated {key}')
            for identifier in links:
                if not isinstance(identifier, str) or identifier not in cues:
                    raise ValueError(f'{label}: unknown {key} ID {identifier!r}')
                row = cues[identifier]
                if key == 'ass_event_ids':
                    if row['speaker'] != speaker:
                        raise ValueError(f'{label}: ASS {identifier} has a different speaker')
                    if not overlaps(event, row):
                        raise ValueError(f'{label}: ASS {identifier} does not overlap speech {start}-{end}')
                    linked_ass.append(row)
                else:
                    # SRT may stay wholly in the lead-in or tail of its ASS display.
                    if not any(overlaps(row, display) for display in linked_ass):
                        raise ValueError(f'{label}: SRT {identifier} at {row["start"]}-{row["end"]} does not overlap a linked ASS display')
                    speakers = set(re.findall(r'^\s*\[?([ABCD])\]?\s*[:：]', row['text'], re.M))
                    if speaker not in speakers:
                        raise ValueError(f'{label}: SRT {identifier} lacks speaker {speaker}')
        display = (min(row['start'] for row in linked_ass), max(row['end'] for row in linked_ass))
        for key, expected in zip(('display_start', 'display_end'), display):
            if key in event and (type(event[key]) not in (int, float)
                    or not math.isfinite(event[key]) or abs(event[key]-expected) > .011):
                raise ValueError(f'{label}: {key} must match linked ASS display boundary {expected}')

    seen = set()
    valid_events = []
    for index, event in enumerate(events, 1):
        label = f'event {index}'
        if event_validator is not None:
            error = next(event_validator.iter_errors(event), None)
            if error is not None:
                record(f'{label}: {error.message[:250]}')
                continue
        label += f' ({",".join(map(str, event.get("utterance_ids", [])))})'
        try:
            validate_event(event, label)
            ids = event['utterance_ids']
            if seen.intersection(ids):
                raise ValueError(f'{label}: repeated utterance ID')
        except (KeyError, TypeError, ValueError) as exc:
            record(str(exc))
        else:
            seen.update(ids)
            valid_events.append(event)
    return valid_events


def reference_alignment_coverage(events, reference, endpoint_tolerance=.5):
    """Give coverage only for valid references with a plausible speech interval."""
    by_id = {row['id']: row for row in reference}
    if not by_id or len(by_id) != len(reference):
        raise RuntimeError('Missing or duplicate organizer utterance IDs')
    matched = set()
    for event in events:
        expected = [by_id.get(key) for key in event['utterance_ids']]
        if any(row is None or row['speaker'] != event['speaker_id'] for row in expected):
            continue
        start = min(row['start'] for row in expected)
        end = max(row['end'] for row in expected)
        if (abs(event['start'] - start) <= endpoint_tolerance
                and abs(event['end'] - end) <= endpoint_tolerance
                and all(min(event['end'], row['end']) > max(event['start'], row['start']) for row in expected)):
            matched.update(row['id'] for row in expected)
    return len(matched) / len(by_id)


def objective_points(metrics):
    weights = {'f1': 30, 'timing': 25, 'overlap': 10, 'overlap_duration_recall': 10, 'format': 5}
    usable = metrics.get('subtitle_usable_fraction', {})
    measured = sum(usable.get(fmt, 1) * sum(weight*metrics['meeting_'+fmt][key]
                                            for key, weight in weights.items())
                   for fmt in ('ass', 'srt')) / 2
    return measured + 10 * metrics['ass_srt_equivalence'] * metrics.get('alignment_valid_fraction', 1)

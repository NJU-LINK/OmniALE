"""Score the original-picture Foley events for Charge and Spring from verified renders."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path

from interval_iou import interval_iou

RUBRIC = 'foley-single-stage-v7-reference-70-15-15'
QUALITY_POINTS = 70
SYNC_POINTS = 15
EVENT_POINTS = QUALITY_POINTS + SYNC_POINTS
QUALITY_FRACTIONS = (0.0, 0.0, 0.5, 1.0)
REFERENCE_KINDS = ('clear', 'blended', 'not_distinct')
CONTEXT_S = 0.5
REQUIRED = ('audible_in_mix', 'correct_object_action', 'all_required_components', 'credible_texture_force')
MIX_CHECKS = {'action_legibility': 5, 'foreground_background': 5, 'sound_continuity': 5}
PROMPT_PATH = Path(__file__).with_name('FOLEY-JUDGE.zh-CN.md')


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def prompt_digest():
    return sha256(PROMPT_PATH.read_bytes()).hexdigest()


def judgment_level(judgment):
    if judgment is None or judgment.get('status') == 'pending' or judgment.get('level', 0) is None:
        return None
    if judgment.get('reference_kind') not in REFERENCE_KINDS:
        raise ValueError('Classify the sound in the reference mix')
    for field in ('evidence', 'reference_evidence', 'comparison'):
        if not isinstance(judgment.get(field), str) or not judgment[field].strip():
            raise ValueError(f'Missing {field} for the A/R comparison')
    if any(type(judgment.get(check)) is not bool for check in REQUIRED):
        raise ValueError('Foley evidence must answer all four listening checks')
    spans = judgment.get('evidence_s', [])
    if spans:
        interval_iou(spans, [])
    matched = judgment['audible_in_mix'] and judgment['correct_object_action']
    level = 0
    if matched:
        level = 1
        if judgment['all_required_components']:
            level = 3 if judgment['credible_texture_force'] else 2
    if level and not spans:
        raise ValueError('Audible matching events need evidence spans')
    if 'level' in judgment and judgment['level'] != level:
        raise ValueError('The reported level must agree with the listening checks')
    return level


def listening_window(reference, duration):
    return max(0, reference[0][0] - CONTEXT_S), min(duration, reference[-1][1] + CONTEXT_S)


def needs_listening(reference, observed, duration):
    # A partial match or a nearby offset is still a quality candidate, even at IoU zero.
    return interval_iou([list(listening_window(reference, duration))], observed) > 0


def event_result(event, observed, judgment, duration, count):
    reference = event['v1_intervals_s']
    iou = interval_iou(reference, observed)
    sync = SYNC_POINTS * iou / count
    eligible = needs_listening(reference, observed, duration)
    level = judgment_level(judgment)
    pending = eligible and level is None
    start, stop = listening_window(reference, duration)
    spans = (judgment or {}).get('evidence_s', [])
    if any(left < start - 1e-6 or right > stop + 1e-6 for left, right in spans):
        raise ValueError('Listening evidence outside the event excerpt')
    supported = eligible and level is not None and interval_iou(spans, observed) > 0
    quality = QUALITY_POINTS * QUALITY_FRACTIONS[level] / count if supported else 0.0
    detail = dict(iou=iou, level=level, reference_s=reference, observed_s=observed,
                  evidence_on_track=supported, needs_listening=eligible,
                  reference_kind=(judgment or {}).get('reference_kind'))
    return dict(id=event['id'], quality_points=quality, sync_points=sync,
                earned_points=quality + sync, pending_points=QUALITY_POINTS / count if pending else 0.0,
                versions={'v1': detail})


def mix_score(review):
    mix = (review or {}).get('mix', {})
    if set(mix) - set(MIX_CHECKS):
        raise ValueError('Unknown mix checks')
    points = {}
    for key, weight in MIX_CHECKS.items():
        row = mix.get(key)
        if row is None:
            points[key] = None
        elif type(row.get('pass')) is not bool or not str(row.get('evidence') or '').strip():
            raise ValueError(f'{key}: expected a pass boolean and audible evidence')
        else:
            points[key] = weight * row['pass']
    return points


def score(oracle, measured, review=None):
    original_events = [row for row in oracle['events'] if row.get('v1_intervals_s')]
    ids = [row['id'] for row in original_events]
    if not ids or len(set(ids)) != len(ids):
        raise ValueError('Expected unique original-picture events')
    if oracle['case'] != measured['case'] or measured.get('verified_render') is not True:
        raise ValueError('Use verified Foley renders from the same case')
    if review and (review.get('scope') != 'submission' or review.get('status') == 'calibration_only'):
        raise ValueError('Expected a submission review, not a calibration')
    if review and review.get('reference_sha256') != oracle.get('source_sha256'):
        raise ValueError('Review is bound to a different original mix')
    if review and (review.get('render_sha256') != measured['render_sha256'] or review.get('rubric') != RUBRIC
                   or review.get('prompt_sha256') != prompt_digest()):
        raise ValueError('Review is bound to a different deliverable or rubric')
    judgments = (review or {}).get('v1', {})
    rows = [event_result(event, measured['v1'].get(event['id'], []), judgments.get(event['id']),
                         oracle['duration_s'], len(ids)) for event in original_events]
    quality = math.fsum(row['quality_points'] for row in rows)
    sync = math.fsum(row['sync_points'] for row in rows)
    mix = mix_score(review)
    events = math.fsum(row['earned_points'] for row in rows)
    pending = math.fsum(row['pending_points'] for row in rows)
    mix_points = sum(v for v in mix.values() if v is not None)
    mix_pending = sum(MIX_CHECKS[k] for k, v in mix.items() if v is None)
    raw = round(events + mix_points, 10)
    engineering = measured.get('engineering_passed')
    official = (not pending and not mix_pending and engineering is True and oracle['status'] == 'frozen'
                and (review or {}).get('status') == 'accepted')
    return {'rubric': RUBRIC, 'quality_score': quality, 'quality_maximum': QUALITY_POINTS,
            'sync_score': sync, 'sync_maximum': SYNC_POINTS,
            'event_score': events, 'event_maximum': EVENT_POINTS, 'event_pending': pending,
            'mix': mix, 'mix_score': mix_points, 'mix_pending': mix_pending, 'subtotal': raw,
            'conditional_upper': round(raw + pending + mix_pending, 10), 'total': raw if official else None,
            'engineering_passed': engineering, 'oracle_status': oracle['status'], 'events': rows}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('oracle', type=Path)
    parser.add_argument('measured', type=Path)
    parser.add_argument('--review', type=Path)
    args = parser.parse_args()
    print(json.dumps(score(read(args.oracle), read(args.measured), read(args.review) if args.review else None),
                     ensure_ascii=False, indent=2))

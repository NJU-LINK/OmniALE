"""R3 content-v3: reject unsupported citations and unsampled absent-class bonuses.

Weights, held-out intervals, 25-degree gate, 100ms grid and time tolerance stay fixed.
The archived v2 remains available. This module does not change candidate files.
"""
import json
from pathlib import Path
import sys
from metrics_v2 import score as base_score, validate, ROOT
from metrics_r1 import identity
from metrics_r3_audited import review_score as review_v2


def corrected_base(obj, gold):
    result = base_score(obj, gold)
    if 'error' in result:
        return result
    present = {e['class'] for e in gold['events']}
    changed = []
    for cls, row in result['temporal']['per_class'].items():
        if cls not in present and row['tp'] == row['fp'] == row['fn'] == 0:
            # This class entered the macro through a prediction, yet missed every
            # sample. It is a false class claim, not a perfectly detected class.
            row['f1'] = 0.
            row['unsampled_false_class_claim'] = True
            changed.append(cls)
    fractions = result['temporal']['per_class'].values()
    result['temporal']['macro_f1'] = sum(r['f1'] for r in fractions) / len(result['temporal']['per_class'])
    result['score'] = round(20 * result['temporal']['macro_f1'] + 20 * result['joint_location']['f1']
                            + 10 * result['episode_coverage']['f1'], 4)
    result['unsampled_false_classes'] = changed
    return result


def relation(q, active):
    sources = lambda cls: {e['source'] for e in active if e['class'] == cls}
    if q == 'q1': return bool(sources('knock'))
    if q == 'q2': return len(sources('speech')) >= 2
    if q == 'q3': return bool(sources('door') and sources('speech'))
    if q == 'q5': return any(len(sources('speech') - {s}) >= 2 for s in sources('instrument'))
    if q == 'q6': return any(len(sources('speech') - {s}) >= 1 for s in sources('footsteps'))
    if q == 'q7': return bool(sources('speech') & sources('footsteps'))
    if q == 'q8': return bool(sources('laughter') and sources('speech'))
    if q == 'q9': return bool(sources('footsteps'))
    return bool(sources('speech'))


def supported_intervals(q, selected, start, end):
    cuts = sorted({start, end, *[max(start, min(end, e[k])) for e in selected for k in ('start', 'end')]})
    intervals = []
    for a, b in zip(cuts, cuts[1:]):
        if b <= a or not relation(q, [e for e in selected if e['start'] < b and e['end'] > a]):
            continue
        if intervals and abs(intervals[-1][1] - a) < 1e-9:
            intervals[-1][1] = b
        else:
            intervals.append([a, b])
    return intervals


def temporal_agreement(a, b, start, end):
    overlap = max(0., min(b, end) - max(a, start))
    union = max(b, end) - min(a, start)
    return overlap / union >= .5 or (abs(a - start) <= .2 + 1e-9 and abs(b - end) <= .2 + 1e-9)


def review_score(obj, events, mapping):
    result = review_v2(obj, events, mapping)
    raw = obj.get('reviews', []) if isinstance(obj, dict) else []
    if not isinstance(raw, list): raw = []
    reviews = {r['id']: r for r in raw if isinstance(r, dict) and isinstance(r.get('id'), str)}
    byid = {e['id']: e for e in events}
    for row in result['rows']:
        row['prior_v2_pass'] = row['pass']
        row['reference_interval_supported'] = False
        row['support_intervals'] = []
        r = reviews.get(row['id'], {})
        if not isinstance(r.get('event_ids'), list) or not all(isinstance(x, str) for x in r['event_ids']):
            row['pass'] = False
            row['schema_error'] = 'event_ids must be an array of strings'
            continue
        if not row['pass']:
            continue
        selected = [byid[key] for key in r['event_ids']]
        intervals = supported_intervals(row['id'], selected, r['start'], r['end'])
        row['support_intervals'] = intervals
        row['reference_interval_supported'] = any(temporal_agreement(a, b, r['start'], r['end']) for a, b in intervals)
        row['pass'] = row['reference_interval_supported']
    result['fraction'] = sum(r['pass'] for r in result['rows']) / len(result['rows'])
    result['points'] = result['fraction'] * 10
    result['version'] = 'r3-review-references-v3'
    return result


def score_project(project):
    project = Path(project)
    if project.is_dir(): project /= 'events.json'
    obj = json.loads(project.read_text(encoding='utf-8'))
    gold = json.loads((ROOT / 'gt/gold.json').read_text(encoding='utf-8'))
    base = corrected_base(obj, gold)
    try: events = validate(obj, gold['classes'])
    except (ValueError, TypeError, KeyError): events = []
    ids = identity(events, gold['events'])
    try: reviews = json.loads(project.with_name('reviews.json').read_text(encoding='utf-8'))
    except (FileNotFoundError, ValueError): reviews = {}
    semantics = review_score(reviews, events, ids['mapping'])
    content = (12 * base.get('temporal', {}).get('macro_f1', 0.) + 12 * base.get('joint_location', {}).get('f1', 0.)
               + 8 * base.get('episode_coverage', {}).get('f1', 0.) + 8 * ids['idf1'] + semantics['points'])
    return dict(score=content, maximum=50, weights=dict(temporal=12, joint_location=12, episode_coverage=8,
                performer_idf1=8, review_semantics=10), scene=dict(clip=gold['source_clip'], start=gold['source_start_seconds']),
                base=base, identity=ids, review_semantics=semantics, version='roomsound-r3-content-audited-v3')


if __name__ == '__main__':
    print(json.dumps(score_project(sys.argv[1]), ensure_ascii=False, indent=2))

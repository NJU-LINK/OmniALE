"""Segmentation-invariant semantic scoring; official labels remain held out."""
import json
import math
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from metrics import angle, direction, match, f1

def validate(obj, classes):
    if not isinstance(obj, dict) or obj.get('version') != 1:
        raise ValueError('version must be 1')
    events = obj.get('events')
    if not isinstance(events, list) or len(events) > 600:
        raise ValueError('events must be an array of at most 600 entries')
    ids = set()
    def number(x):
        return type(x) in (int, float) and math.isfinite(x)
    for e in events:
        if not isinstance(e, dict):
            raise ValueError('event must be an object')
        if not isinstance(e.get('id'), str) or not e['id'] or e['id'] in ids:
            raise ValueError('nonempty unique event id required')
        ids.add(e['id'])
        if e.get('class') not in classes or not isinstance(e.get('source'), str) or not e['source']:
            raise ValueError('invalid class or source')
        if not all(number(e.get(k)) for k in ('start', 'end')) or not 0 <= e['start'] < e['end'] <= 60:
            raise ValueError('invalid finite interval')
        points = e.get('trajectory')
        if not isinstance(points, list) or not 1 <= len(points) <= 1000:
            raise ValueError('invalid trajectory')
        last = -1
        for p in points:
            if not isinstance(p, dict) or not all(number(p.get(k)) for k in ('time', 'azimuth', 'elevation')):
                raise ValueError('invalid finite keyframe')
            if not (last < p['time'] <= 60 and -180 <= p['azimuth'] <= 180 and -90 <= p['elevation'] <= 90):
                raise ValueError('out of range or unordered keyframe')
            last = p['time']
    return events

def score(obj, gold):
    gt = gold['events']
    try:
        pr = validate(obj, gold['classes'])
    except (ValueError, TypeError, KeyError) as e:
        return {'score': 0, 'maximum': 50, 'error': str(e)}
    classes = sorted({e['class'] for e in gt + pr})
    counts = {c: [0, 0, 0] for c in classes}
    joint = [0, 0, 0]
    gcover, pcover = [0] * len(gt), [0] * len(pr)
    glength, plength = [0] * len(gt), [0] * len(pr)
    for i in range(600):
        t = (i + .5) / 10
        gi = [j for j, e in enumerate(gt) if e['start'] <= t < e['end']]
        pi = [j for j, e in enumerate(pr) if e['start'] <= t < e['end']]
        gc, pc = {gt[j]['class'] for j in gi}, {pr[j]['class'] for j in pi}
        for c in classes:
            counts[c][0] += c in gc and c in pc
            counts[c][1] += c in pc and c not in gc
            counts[c][2] += c in gc and c not in pc
        edges = [[j for j in gi if pr[k]['class'] == gt[j]['class'] and
                  angle(direction(pr[k], t), direction(gt[j], t)) <= 25] for k in pi]
        m = match(edges, len(pi))
        joint[0] += m
        joint[1] += len(pi) - m
        joint[2] += len(gi) - m
        for k, targets in zip(pi, edges):
            plength[k] += 1
            pcover[k] += bool(targets)
        for j in gi:
            glength[j] += 1
            gcover[j] += any(j in targets for targets in edges)
    per_class = {c: {'tp': x[0], 'fp': x[1], 'fn': x[2], 'f1': f1(*x)} for c, x in counts.items()}
    temporal = sum(x['f1'] for x in per_class.values()) / max(1, len(classes))
    spatial = f1(*joint)
    # Per-gold-episode recall and duration-weighted prediction precision make
    # splitting invariant. Duplicated sources still lose joint F1 above.
    recall = sum(c / n for c, n in zip(gcover, glength) if n) / max(1, sum(n > 0 for n in glength))
    precision = sum(pcover) / max(1, sum(plength))
    coverage = 2 * precision * recall / (precision + recall) if precision + recall else 0
    return {'score': round(20 * temporal + 20 * spatial + 10 * coverage, 4), 'maximum': 50,
            'temporal': {'macro_f1': temporal, 'per_class': per_class},
            'joint_location': {'f1': spatial, 'tp': joint[0], 'fp': joint[1], 'fn': joint[2]},
            'episode_coverage': {'f1': coverage, 'precision': precision, 'recall': recall,
                                 'predicted': len(pr), 'gold': len(gt)},
            'limitations': ['Official audible boundaries have not been independently human re-annotated.',
                            '25-degree gate and 100ms sampling are not a full perceptual judgment.']}

if __name__ == '__main__':
    print(json.dumps(score(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')),
                           json.loads((ROOT / 'gt/gold.json').read_text(encoding='utf-8'))), indent=2))

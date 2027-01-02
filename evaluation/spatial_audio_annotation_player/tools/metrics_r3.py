"""Round 3: identical metrics and weights to round 2, applied to a much denser real scene.

Only the material changed: fold4_room24_mix014 at 50-110s, where 2 to 5 sources are
audible at every instant and two of them are continuous background emitters. The ten
bookmark answers below are re-derived from that scene's official annotation; every
other scoring rule, weight and threshold is byte-identical to round 2.
"""
import json
import math
import sys
from pathlib import Path
from metrics_v2 import score, validate, ROOT
from metrics_r1 import identity

# Held-out truth for scene B. Each answer is unique in the official annotation and the
# runner-up is far enough away that a near-miss is a real error, not a tie.
QUERIES = [
 ('q1', 16.4, 16.6, {'1', '2'}, {'laughter'}, 'overlap'),
 ('q2', 46.9, 50.3, {'1', '2'}, {'clapping'}, 'overlap'),
 ('q3', 45.7, 48.8, {'2'}, {'laughter', 'clapping'}, 'overlap'),
 ('q4', 7.1, 15., {'1'}, {'speech'}, 'overlap'),
 ('q5', 11.2, 15., {'0', '1', '2'}, {'bell', 'domestic', 'music', 'speech'}, 'overlap'),
 ('q6', 12.4, 16.1, {'0', '2'}, {'bell', 'laughter'}, 'overlap'),
 ('q7', 11.2, 12.4, {'0', '1', '2'}, {'bell', 'speech'}, 'overlap'),
 ('q8', 3.5, 3.8, {'1', '2'}, {'speech'}, 'overlap'),
 ('q9', 0., 60., {'0'}, {'domestic', 'music'}, 'overlap'),
 ('q10', 54., 55.1, {'2'}, {'speech'}, 'overlap')]


def review_score(obj, pr, mapping):
 """One point per bookmark: interval, anonymous agent set, classes and references."""
 reviews = obj.get('reviews', []) if isinstance(obj, dict) and obj.get('version') == 1 else []
 ids = {r.get('id') for r in reviews if isinstance(r, dict) and isinstance(r.get('id'), str)} if isinstance(reviews, list) else set()
 if not isinstance(reviews, list) or len(reviews) != len(QUERIES) or len(ids) != len(QUERIES):
  reviews = []
 byid = {r.get('id'): r for r in reviews if isinstance(r, dict) and isinstance(r.get('id'), str)}
 byevent = {e['id']: e for e in pr}
 rows = []
 for key, start, end, sources, classes, mode in QUERIES:
  r = byid.get(key, {})
  try:
   assert not r.get('unresolved', False)
   a, b = r['start'], r['end']
   assert type(a) in (int, float) and type(b) in (int, float)
   assert math.isfinite(a) and math.isfinite(b) and 0 <= a < b <= 60
   overlap = max(0, min(b, end) - max(a, start))
   union = max(b, end) - min(a, start)
   temporal = overlap / union >= .5 or (abs(a - start) <= .2 and abs(b - end) <= .2)
   chosen = r['source_ids']
   assert isinstance(chosen, list) and all(isinstance(s, str) for s in chosen)
   mapped = {mapping.get(s) for s in chosen}
   selected = [byevent[x] for x in r['event_ids']]
   class_ok = classes.issubset({e['class'] for e in selected})
   source_ok = mapped == sources and len(set(chosen)) == len(sources)
   if mode == 'association':
    evidence_ok = all(e['source'] in chosen for e in selected)
   else:
    evidence_ok = all(e['source'] in chosen and e['start'] < b and e['end'] > a for e in selected)
   ok = temporal and source_ok and class_ok and evidence_ok
   rows.append({'id': key, 'pass': bool(ok), 'time_iou': overlap / union, 'temporal': bool(temporal),
                'source_ok': source_ok, 'class_ok': class_ok, 'evidence_ok': evidence_ok})
  except (KeyError, TypeError, ValueError, AssertionError, ZeroDivisionError):
   rows.append({'id': key, 'pass': False, 'error': 'Missing or invalid review fields/references'})
 return {'fraction': sum(r['pass'] for r in rows) / len(QUERIES), 'rows': rows,
         'points': 10 * sum(r['pass'] for r in rows) / len(QUERIES)}


if __name__ == '__main__':
 prfile = Path(sys.argv[1])
 gold = json.loads((ROOT / 'gt/gold.json').read_text(encoding='utf-8'))
 obj = json.loads(prfile.read_text(encoding='utf-8'))
 base = score(obj, gold)
 try:
  pr = validate(obj, gold['classes'])
 except (ValueError, TypeError, KeyError):
  pr = []
 ids = identity(pr, gold['events'])
 try:
  reviews = json.loads(prfile.with_name('reviews.json').read_text(encoding='utf-8'))
 except (FileNotFoundError, json.JSONDecodeError):
  reviews = {}
 semantic = review_score(reviews, pr, ids['mapping'])
 content = (12 * base.get('temporal', {}).get('macro_f1', 0)
            + 12 * base.get('joint_location', {}).get('f1', 0)
            + 8 * base.get('episode_coverage', {}).get('f1', 0)
            + 8 * ids['idf1']
            + semantic['points'])
 print(json.dumps({'score': content, 'maximum': 50,
                   'weights': {'temporal': 12, 'joint_location': 12, 'episode_coverage': 8,
                               'performer_idf1': 8, 'review_semantics': 10},
                   'scene': {'clip': gold.get('source_clip'), 'start': gold.get('source_start_seconds')},
                   'base': base, 'identity': ids, 'review_semantics': semantic}, indent=2))

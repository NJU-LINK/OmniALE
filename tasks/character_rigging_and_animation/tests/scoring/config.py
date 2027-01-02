"""Read the scoring configuration."""
import hashlib
import json
import math
from pathlib import Path

import yaml

TESTS = Path(__file__).resolve().parents[1]
TASK = TESTS.parent
RUBRIC = TESTS / 'rubric.yaml'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(path):
    with path.open('rb') as stream:
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def weights(rubric):
    rows = rubric['categories'].values()
    objective = sum(row['objective'] for row in rows)
    visual = sum(sum(row['checklist'].values()) for row in rows)
    return objective, visual


def load():
    rubric = yaml.safe_load(RUBRIC.read_text(encoding='utf-8'))
    objective, visual = weights(rubric)
    points = [p for row in rubric['categories'].values()
              for p in [row['objective'], *row['checklist'].values()]]
    if any(type(p) not in (int, float) or not math.isfinite(p) or p < 0 for p in points):
        raise ValueError('Invalid rubric weights')
    if not math.isclose(objective + visual, 100):
        raise ValueError('Rubric weights must sum to 100')
    layer = rubric['layer_2']
    checklist = read(TESTS / layer['checklist'])
    actual = {f"{row['actor']}/{row['criterion']}" if row['criterion'] != 'face' else 'face'
              for row in checklist['checks']}
    expected = {key for row in rubric['categories'].values() for key in row['checklist']}
    critical = {row['id'] for row in checklist['checks'] if row.get('critical') is True}
    if actual != expected or critical != set(layer['critical_items']) or checklist['version'] != layer['protocol']:
        raise ValueError('Rubric and checklist disagree')
    if not set(rubric['layer_0']['early_zero_gates']) <= set(rubric['layer_0']['gates']):
        raise ValueError('Unknown early-zero gate')
    return rubric

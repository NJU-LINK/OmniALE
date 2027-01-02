"""Content score and accounting for the two dependent B allocations."""
import math

from settings import RUBRIC

ITEMS = RUBRIC['layer1']['score_items']
FACTORS = ('q_geom', 'q_visual_b', 'q_perf', 'f_area', 'q_visual_a', 'q_pres', 'audio_compliance')


def unit(value):
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError('Metric must be finite and in [0,1]')
    return float(value)


def total(metrics):
    weights = RUBRIC['layer1']['b_weights']
    factors = {key: unit(metrics[key]) for key in FACTORS}
    event_f1 = unit(metrics['joint_event_f1'])
    anchor = factors['audio_compliance'] * event_f1
    q_perf = factors['q_perf']
    performance = anchor * weights['performance_quality'] * q_perf
    presentation = anchor * weights['teaching_presentation'] * math.sqrt(q_perf) * factors['q_pres']
    ledger = {}
    for key, maximum, evidence in ITEMS['A']:
        measured = unit(metrics[key])
        earned = maximum * measured
        ledger[key] = dict(group='A', maximum=maximum, metric=measured, factor=1.,
                           earned=earned, unearned=maximum-earned, evidence=evidence)
    parts = {'A': math.fsum(item['earned'] for item in ledger.values()), 'B': performance + presentation}
    maxima = {'A': sum(item['maximum'] for item in ledger.values()),
              'B': weights['performance_quality'] + weights['teaching_presentation']}
    score = math.fsum(parts.values())
    return {**factors, 'joint_event_f1': event_f1,
            'b_performance_earned': performance, 'b_presentation_earned': presentation,
            'item_ledger': ledger, 'parts': parts, 'raw': score, 'component_maxima': maxima,
            'score': score, 'reward': score / RUBRIC['layer1']['total_points']}

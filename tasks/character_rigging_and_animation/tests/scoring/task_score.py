"""Assemble content scores, technical gates independently."""
from config import weights
from visual_judge.qualification import combine_fractions


def all_measured(values):
    """A measured failure is decisive even when other checks are pending."""
    values = tuple(values)
    if any(value is False for value in values):
        return False
    return True if all(value is True for value in values) else None


def assemble(rubric, gates, parts=None, judge=None, *, evidence=None, reason=None):
    gates = {key: gates.get(key) for key in rubric['layer_0']['gates']}
    layer_0_passed = all_measured(gates.values())
    objective_weight, visual_weight = weights(rubric)
    objective = {
        key: {'fraction': parts[key], 'max_points': row['objective'],
              'points': parts[key] * row['objective']}
        for key, row in rubric['categories'].items() if parts is not None and key in parts
    }
    objective_complete = len(objective) == len(rubric['categories'])
    critical = {} if judge is None else {item['id']: item['label']
                                         for item in judge['items'] if item['critical']}
    qualified = bool(judge and judge['source'] != 'offline_mock' and judge['qualified'] is True)
    categories = {}
    total = visual_points = None
    early_zero = any(gates[key] is False for key in rubric['layer_0']['early_zero_gates'])
    status = 'scoring_incomplete'
    if early_zero:
        total = 0
        status = 'hard_gate_failed'
    elif objective_complete and judge is not None and judge['semantic_complete']:
        split = combine_fractions(parts, judge, rubric)
        total = sum(a + b for a, b in split.values())
        visual_points = sum(b for _, b in split.values())
        for key, (a, b) in split.items():
            row = rubric['categories'][key]
            cap = row['objective'] + sum(row['checklist'].values())
            categories[key] = {'fraction': (a + b) / cap, 'max_points': cap, 'points': round(a + b, 3)}
        status = 'offline_mock_scored' if judge['source'] == 'offline_mock' else 'scored'

    return {'schema_version': 1, 'task_id': 'character_rigging_and_animation', 'rubric_status': rubric['status'],
            'scoring_version': rubric['scoring_version'], 'scoring_protocol': rubric['scoring_protocol'],
            'status': status, 'score': None if total is None else round(total, 3),
            'passed': None, 'pass_criteria_status': rubric['pass_criteria']['status'], 'score_complete': total is not None,
            'certified': False, 'ranking_eligible': False, 'reason': reason, 'categories': categories,
            'layer_0': {'passed': layer_0_passed, 'early_zero_failed': early_zero, 'gates': gates},
            'layer_1': {'max_points': objective_weight, 'metrics': objective,
                        'points': round(sum(row['points'] for row in objective.values()), 3)
                        if objective_complete else None},
            'layer_2': {'max_points': visual_weight, 'protocol': rubric['layer_2']['protocol'],
                        'status': judge['status'] if judge else 'pending', 'source': judge['source'] if judge else None,
                        'condition_sha256': judge.get('condition_sha256') if judge else None,
                        'qualified': qualified, 'items': judge['items'] if judge else [],
                        'group_fractions': judge['fractions'] if judge else {},
                        'points': round(visual_points, 3) if visual_points is not None else None,
                        'critical': critical},
            'evidence': evidence or {}}

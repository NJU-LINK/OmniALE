"""Validate answer-level evidence and derive weighted binary subtotals."""
from math import isfinite
from collections import defaultdict
import json
from pathlib import Path


def validate_review_profile(checklist, receipt, *, command=False):
    # An unmarked machine result must not fall through as a human review.
    if (type(checklist.get('votes')) is not int or checklist['votes'] != 1
            or checklist.get('judge_model') != 'gemini-helium'
            or checklist.get('thinking_level') != 'HIGH'):
        raise ValueError('Expected the current one-vote checklist')
    if not isinstance(receipt, dict):
        raise ValueError('Expected a review object')
    machine = command or any(key in receipt for key in (
        'model', 'thinkingLevel', 'judge_policy', 'actual_votes', 'votes',
        'formal_eligible', 'validation_only', 'host_record'))
    if machine:
        if (receipt.get('model') != 'gemini-helium'
                or receipt.get('thinkingLevel') != 'HIGH'
                or receipt.get('judge_policy') != 'gemini-helium-single-v1'
                or any(type(receipt.get(k)) is not int or receipt[k] != 1
                       for k in ('actual_votes','votes'))):
            raise ValueError('Expected exactly one gemini-helium HIGH review')
    else:
        reviewers = receipt.get('reviewers')
        names = [reviewers.get(k) for k in ('A','B')] if isinstance(reviewers, dict) else []
        if (receipt.get('draft') is not False or receipt.get('status') != 'reviewed'
                or len({n.strip() for n in names if isinstance(n,str) and n.strip()}) != 2):
            raise ValueError('Expected a completed human review or a one-vote machine receipt')
    rows = receipt.get('binary_observations')
    if not isinstance(rows, dict) or set(rows) != {i['id'] for i in checklist['items']}:
        raise ValueError('Expected exactly one answer per checklist item')

def aggregate(checklist, observations):
    if not isinstance(observations, dict):
        raise ValueError("Atomic observations must be keyed by criterion ID.")
    items = {item["id"]: item for item in checklist["items"]}
    if observations.keys() - items.keys():
        raise ValueError("Unknown atomic criterion.")
    groups = defaultdict(lambda: [0.0, 0.0, 0.0])
    assessed = {}
    gate_answers = defaultdict(list)
    equivalents = defaultdict(list)
    for key, item in items.items():
        answer = observations.get(key)
        if key in observations:
            if not isinstance(answer, dict) or type(answer.get("value")) is not bool:
                raise ValueError(f"{key} requires a boolean value.")
            if not isinstance(answer.get("evidence"), str) or not answer["evidence"].strip():
                raise ValueError(f"{key} requires an evidence citation.")
            assessed[key] = answer
        value = None if answer is None else answer["value"]
        scope = item.get("gate")
        if scope:
            gate_answers[scope].append(value)
        group = item.get("score_group")
        if group:
            weight = item["weight"]
            if not isfinite(weight) or weight <= 0:
                raise ValueError(f"{key} has invalid weight.")
            alternative = item.get("equivalence_group")
            if alternative:
                equivalents[group, alternative].append((weight, value, item.get("optional_group", False)))
                continue
            result = groups[group]
            result[0] += weight
            if value is None:
                result[2] += weight
            elif value:
                result[1] += weight
    for (group, _), candidates in equivalents.items():
        weight = max(row[0] for row in candidates)
        any_yes = any(value is True for _, value, _ in candidates)
        any_pending = any(value is None for _, value, _ in candidates)
        optional = all(row[2] for row in candidates)
        result = groups[group]
        if any_yes:
            result[0] += weight
            result[1] += weight
        elif any_pending:
            result[0] += weight
            result[2] += weight
        elif not optional:
            result[0] += weight
    gate_values = {}
    for group, values in gate_answers.items():
        gate_values[group] = False if False in values else None if None in values else True
    return dict(
        criterion_count=len(items), answered=len(assessed), complete=len(items)==len(assessed),
        critical_failures=[key for key, answer in assessed.items()
                           if items[key].get("critical") and not answer["value"]],
        gates=gate_values, answers=assessed,
        groups={k: {"maximum": round(m,10), "awarded": round(y,10),
                    "pending": round(u,10)} for k,(m,y,u) in groups.items()})

def read_checklist(path):
    with Path(path).open(encoding="utf-8") as stream:
        return json.load(stream)

def total_score(case, metrics, binary, objective, verified):
    """Combine score-bearing Yes answers with the objective measurements."""
    from math import isfinite
    groups = binary['groups']
    def points(key):
        return groups[key]['awarded']
    def ratio(key):
        return points(key) / groups[key]['maximum']
    def meter(name, cap):
        value = objective.get(name)
        if type(value) not in (float,int) or not isfinite(value) or not 0 <= value <= cap:
            raise ValueError(f"Missing or invalid objective metric {name} (0–{cap}).")
        return value
    def add(base, *names):
        return base + sum(points(name) for name in names)

    if case == '03':
        if metrics.get('applause', {}).get('state') != 'measured':
            raise ValueError("The full broadcast and calibrated applause reference are required.")
        return meter('match_report_points', 100)
    if case == '04':
        return add(metrics['anonymization']['verified_subtotal'], 'privacy_points')
    if case in ('05','15'):
        picture = add(meter('picture_objective_points', 60), 'visual_review')
        audio = add(metrics['restoration_audio']['automatic_total'], 'audio_review')
        verified.update(picture_points=picture, audio_points=audio)
        return picture + audio
    if case == '06':
        g, p = ratio('grounding'), ratio('process')
        f, l, r = metrics['fact_accuracy'], meter('navigation', 1), ratio('browser')
        verified.update(fact_accuracy=f, evidence_grounding=g, browser_acceptance=r)
        return 100 * f * (.5 + .5 * (.5*g + .2*p + .15*l + .15*r))
    if case == '07':
        binary_maximum = sum(group['maximum'] for group in groups.values())
        objective_maximum = max(0.0, 100 - binary_maximum)
        automatic = meter('animation_objective', objective_maximum) if objective_maximum > 1e-8 else 0
        return sum(points(k) for k in groups) + automatic
    if case == '08':
        h, a, d = (ratio(k) for k in ('H','A','D'))
        return meter('chapter_weighted_content',100) * (.70*h + .20*a + .10*d)
    if case in ('09','18'):
        maxima = objective['rubric_maxima']
        values = {k: (ratio(k)*cap if k in groups else meter(k,cap)) for k,cap in maxima.items()}
        if case == '09':
            return sum(values.values())
        prefixes = {s:sum(v for k,v in values.items() if k.startswith(s+'_')) for s in 'ETAV'}
        return 100 * ((prefixes['E']+prefixes['T'])/30) * (prefixes['A']/70) * prefixes['V']
    if case in ('10','20'):
        visual = 45*ratio('V_fact')+35*ratio('V_relation')+5*ratio('V_reveal')+15*ratio('V_timely')
        return visual * points('Q') / 65
    if case in ('12','19'):
        return add(meter('caption_objective_points',90), 'readability')
    if case == '17':
        audio = add(metrics['role_stems']['subtotal'],'audio_review')
        return 100 * (meter('visual_edge_points',70)/70) * (audio/30)
    raise ValueError("This historical package has no current formal scoring path.")

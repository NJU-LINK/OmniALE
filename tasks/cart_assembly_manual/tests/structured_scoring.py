"""Code scoring for assembly facts and playback intervals."""

from collections import Counter, defaultdict
from fractions import Fraction

from delivery_checks import interval, schema_check, strict_json
from score_time import evaluate_intervals

DURATION_S = 1110.953
TIME_POINTS_PER_QUESTION = 3


def read_questions(path, schema):
    data = strict_json(path)
    schema_check(data, schema, schema)
    for answer in data["questions"].values():
        for row in answer.get("evidence", []):
            interval(row, DURATION_S)
    return data["questions"]


def chain_conditions(chain):
    """Check Q08's four separate facts from the submitted action sequence."""
    drops = [
        index for index, step in enumerate(chain)
        if step["action"] == "drop" and step["object"] == "bracket"
        and step["state"] in ("observed", "completed")
    ]

    def recovery(index):
        drop = drops[index]
        next_drop = drops[index + 1] if index + 1 < len(drops) else len(chain)
        following = chain[drop + 1:next_drop]
        return any(step["action"] in ("retrieve", "pick") and step["object"] == "bracket"
                   and step["state"] in ("observed", "completed") for step in following)

    return {
        "drop_count": len(drops) == 2,
        "first_recovery": bool(drops) and recovery(0),
        "intervening_attempt": len(drops) >= 2 and any(
            step["action"] == "install" and step["object"] == "bracket" and step["state"] == "attempted"
            for step in chain[drops[0] + 1:drops[1]]
        ),
        "second_recovery": len(drops) >= 2 and recovery(1),
    }


def match_facts(questions, answer_atoms, rules):
    values = {}
    for atom in answer_atoms:
        qid = atom["question"]
        index = int(atom["id"].split("-F")[-1]) - 1
        expected = rules[qid][index]
        answer = questions.get(qid, {}).get("facts", {})
        if isinstance(expected, dict) and "chain_test" in expected:
            match = chain_conditions(answer.get("event_chain", []))[expected["chain_test"]]
        else:
            alternatives = expected if isinstance(expected, list) else [expected]
            match = any(all(answer.get(key) == value for key, value in variant.items())
                        for variant in alternatives)
        values[atom["id"]] = int(match)
    return values


def score_facts(answer_atoms, values):
    by_question = defaultdict(list)
    for atom in answer_atoms:
        by_question[atom["question"]].append(values[atom["id"]])
    details = [
        {"id": qid, "matched": sum(matches), "required": len(matches),
         "points": 5 if all(matches) else 0}
        for qid, matches in by_question.items()
    ]
    return sum(row["points"] for row in details), details


def evidence_key(row):
    return row["role"], row["modality"], row["occurrence"]


def score_time(questions, time_truth, roles):
    """Associate stable event keys before applying temporal overlap checks."""
    total = Fraction(0)
    details = []
    for question in time_truth["questions"]:
        qid = question["question"]
        rows = questions.get(qid, {}).get("evidence", [])
        intervals_by_event = defaultdict(list)
        for row in rows:
            intervals_by_event[evidence_key(row)].append((row['start_s'], row['end_s']))
        occurrences = Counter()
        hits = 0
        events = question["events"]
        for role, event in zip(roles[qid], events, strict=True):
            pair = (role, event["modality"])
            occurrences[pair] += 1
            key = (*pair, occurrences[pair])
            intervals = intervals_by_event.get(key, [])
            options = [event["reference"], *event.get("alternativeReferences", [])]
            composite = len(event['sourceEventIds']) > 1 and len(options) == 1
            duplicate = len(intervals) > 1 and not composite
            overlaps = [evaluate_intervals(intervals, bounds) for bounds in options] if intervals and not duplicate else []
            hit = any(row["tiouPass"] for row in overlaps)
            hits += hit
            details.append({
                "id": event["id"], "value": int(hit),
                "duplicate_same_identity": duplicate,
                "tiou": max((row["tiou"] for row in overlaps), default=None),
            })
        total += TIME_POINTS_PER_QUESTION * Fraction(hits, len(events))
    return total, details

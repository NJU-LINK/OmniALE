"""Validate the blind listening checks used by the host judge."""
from score_singing import CHECKS, RATINGS

WINDOWS = ((0, 10), (10, 20), (20, 30))


def parse_checks(payload, dimension, candidate_label):
    checks = payload.get('checks')
    if not isinstance(checks, dict) or set(checks) != set(CHECKS[dimension]):
        raise ValueError('Incorrect list of listening checks')
    rows = {}
    for check, row in checks.items():
        if row is None:
            rows[check] = None
            continue
        if not isinstance(row, dict):
            raise ValueError(f'{check}: expected a listening result object')
        evidence = row.get('evidence')
        if not isinstance(evidence, str) or not evidence.strip():
            raise ValueError(f'{check}: missing listening evidence')
        if dimension == 'timbre_similarity':
            winner, match = row.get('winner'), row.get('match')
            if winner not in ('A', 'B', 'tie') or match not in RATINGS:
                raise ValueError(f'{check}: invalid blind comparison')
            references = sum(f'R{i}' in evidence.upper() for i in range(1, 4))
            if winner == candidate_label and match != 'fail' and (references < 2 or candidate_label not in evidence):
                raise ValueError(f'{check}: insufficient comparison evidence')
            rows[check] = dict(rating=match if winner == candidate_label else 'fail', evidence=evidence)
        else:
            if row.get('rating') not in RATINGS:
                raise ValueError(f'{check}: invalid listening rating')
            rows[check] = dict(rating=row['rating'], evidence=evidence)
    return rows

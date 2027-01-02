"""Validate one binary ballot with explicit evidence from a finished response."""
from gemini_api import parse_json


def parse_decisions(response, expected):
    answer = parse_json(response)
    rows = answer.get('criteria') if isinstance(answer, dict) else None
    if not isinstance(rows, list):
        raise ValueError('Missing judge decisions')
    result = {}
    for row in rows:
        ident = row.get('id') if isinstance(row, dict) else None
        if not isinstance(ident, str) or ident not in expected or ident in result:
            raise ValueError('Unknown or repeated criterion')
        reason, evidence = row.get('reason'), row.get('evidence')
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError('Missing judge reason')
        if not isinstance(evidence, str) or not evidence.strip():
            raise ValueError('Missing judge evidence location')
        passed, sufficient = row.get('pass'), row.get('evidence_sufficient')
        if type(passed) is not bool or type(sufficient) is not bool:
            raise ValueError('Invalid binary decision or evidence sufficiency')
        result[ident] = {'pass': passed and sufficient, 'reason': reason, 'evidence': evidence,
                         'evidence_sufficient': sufficient}
    if result.keys() != set(expected):
        raise ValueError('Missing judge decisions for required criteria')
    return result

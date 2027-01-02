"""Score the host-owned Sprite review against the current fact and submission binding."""
from collections import Counter
import hashlib
import json
import math
import re
import shlex
import subprocess

from binary_review import aggregate, total_score

FACT_IDS = {f'F{i:02}' for i in range(1, 7)}
FACT_GROUPS = {'V_fact', 'V_relation', 'V_reveal', 'V_timely'}
OBJECTIVE_WEIGHTS = {'20-Q-mix': 5, '20-Q-rebuild': 15, '20-Q-toggle': 10}
MODEL = 'gemini-helium'


POLICY = 'gemini-helium-single-v1'


def unique_object(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError('Duplicate review fields or criterion IDs')
    return out


def validate_profile(checklist):
    if (checklist.get('judge_model') != MODEL or checklist.get('thinking_level') != 'HIGH'
            or type(checklist.get('votes')) is not int or checklist['votes'] != 1
            or checklist.get('temperature') != 0):
        raise ValueError('Expected the pinned single-pass Gemini checklist')


def validation_scope(receipt):
    """Keep standalone lab and trusted host machine evidence distinct."""
    if not isinstance(receipt, dict) or receipt.get('formal_eligible') is not False:
        raise ValueError('Expected a machine observation, not a certified score')
    if (receipt.get('human_reviewed', False) is not False or receipt.get('reviewers')
            or any(key in receipt for key in ('score','total_score','component_scores'))):
        raise ValueError('Expected machine observations without precomputed scores')
    if receipt.get('validation_only') is True:
        if receipt.get('review_kind', 'machine_validation') != 'machine_validation':
            raise ValueError('Mismatched lab receipt')
        return True
    if (receipt.get('validation_only') is not False or receipt.get('status') != 'machine_benchmark'
            or receipt.get('review_kind') != 'machine_benchmark' or receipt.get('human_reviewed') is not False
            or receipt.get('scope') != 'benchmark_machine_review' or receipt.get('finishReason') != 'STOP'
            or receipt.get('modelVersion') != 'gemini-helium' or receipt.get('judge_policy') != 'gemini-helium-single-v1'
            or not isinstance(receipt.get('evidence_sha256'),str) or len(receipt['evidence_sha256']) != 64
            or any(c not in '0123456789abcdef' for c in receipt['evidence_sha256'])):
        raise ValueError('Invalid benchmark machine receipt')
    return False


def machine_metadata(receipt):
    validation_scope(receipt)
    if (not isinstance(receipt, dict) or receipt.get('model') != MODEL
            or receipt.get('judge_policy') != POLICY or receipt.get('thinkingLevel') != 'HIGH'
            or any(type(receipt.get(k)) is not int or receipt[k] != 1 for k in ('actual_votes', 'votes'))
            or receipt.get('reviewers') or any(k in receipt for k in ('total_score', 'component_scores'))
            or not isinstance(receipt.get('evidence_sha256'), str)
            or not re.fullmatch('[0-9a-f]{64}', receipt['evidence_sha256'])):
        raise ValueError('Expected one bound Gemini HIGH review')
    return {k: receipt[k] for k in ('model', 'judge_policy', 'thinkingLevel', 'votes',
                                    'actual_votes', 'evidence_sha256', 'validation_only', 'formal_eligible')}


def cited_observations(receipt):
    observations = receipt['binary_observations']
    if not isinstance(observations, dict):
        raise ValueError('Expected observations by criterion')
    for key, row in observations.items():
        if not isinstance(row, dict) or set(row) != {'value', 'evidence'}:
            raise ValueError('Invalid observation fields for '+key)
        citation = row['evidence']
        if (not isinstance(citation, str) or not re.search(
                r'\d+:\d{2}|\d+(?:\.\d+)?\s*(?:s\b|sec|秒)|(?:frames?|帧|第|time|t=)\s*#?\s*\d+'
                r'|\d+\.\d+\s*[-–]|(?:preview|source|accessible)\.mp4\s*[@#]?\s*\d+',
                citation, re.I)):
            raise ValueError('Missing time or frame citation for '+key)
    return observations


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique_object)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def bindings(task, submission, checklist):
    files = {}
    for path in sorted(submission.rglob('*')):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError('Unexpected entry in sealed submission')
        if path.is_file():
            files[path.relative_to(submission).as_posix()] = digest(path)
    # Keep the shared host gateway schema. The checklist digest transitively binds
    # the exact fact definitions and version included in the prompt.
    return dict(task_id=task.name, files=files, checklist_sha256=digest(checklist))


def load_protocol(tests):
    path = tests/'judge_prompts/checklist.json'
    checklist = read(path)
    validate_profile(checklist)
    ref_bytes = (tests/'ground_truth/visual_reference.json').read_bytes().replace(b'\r\n', b'\n')
    reference = json.loads(ref_bytes.decode('utf-8-sig'))
    metadata = checklist['reference']
    if (checklist['version'] != 'sprite-bound-yes-no-v2'
            or metadata['version'] != 'sprite-visual-facts-v1'
            or reference['version'] != metadata['version']
            or hashlib.sha256(ref_bytes).hexdigest() != metadata['sha256']):
        raise ValueError('Visual reference version/hash does not match the checklist')
    facts = reference['facts']
    if Counter(row['id'] for row in facts) != Counter(FACT_IDS) or set(reference['tracking']) != FACT_IDS:
        raise ValueError('Visual reference must contain F01–F06 exactly once')
    by_id = {row['id']: row for row in facts}
    for row in facts:
        start, end = row['interval']
        if (not 0 <= start < end <= 81
                or not 0 <= row['earliest_knowable'] < row['latest_useful'] <= 81
                or any(not isinstance(row[key], str) or not row[key].strip()
                       for key in ('subject', 'action', 'from_state', 'to_state', 'evidence'))
                or not row['acceptable_variants']
                or any(not isinstance(v, str) or not v.strip() for v in row['acceptable_variants'])):
            raise ValueError('Visual fact is missing definition, timing, or alternatives: '+row['id'])
    pairs = Counter()
    for item in checklist['items']:
        group = item.get('score_group')
        if group in FACT_GROUPS:
            scope = item['scope']
            fact_id = scope['fact_id']
            if scope['reference_fact'] != by_id.get(fact_id):
                raise ValueError('Visual fact mismatch in '+item['id'])
            pairs[fact_id, group] += 1
        if item.get('executor') == 'objective':
            raise ValueError('Objective measurements must not be sent to review')
    if pairs != Counter((fact_id, group) for fact_id in FACT_IDS for group in FACT_GROUPS):
        raise ValueError('Checklist must bind four observations to each of F01–F06')
    objective = read(tests/'judge_prompts/objective_items.json')
    if (objective['version'] != 'sprite-objective-v1' or len(objective['items']) != 3
            or {item['id']: item['weight'] for item in objective['items']} != OBJECTIVE_WEIGHTS
            or any(item.get('score_group') != 'Q' or item.get('executor') != 'objective'
                   for item in objective['items'])):
        raise ValueError('Objective checklist configuration mismatch')
    full = {**checklist, 'items': checklist['items'] + objective['items']}
    ids = [item['id'] for item in full['items']]
    if len(checklist['items']) != 32 or len(set(ids)) != len(ids):
        raise ValueError('Duplicate or missing checklist criterion IDs')
    if sum(item['weight'] for item in full['items'] if item.get('score_group') == 'Q') != 65:
        raise ValueError('Q maximum must remain 65')
    return path, checklist, full


def pending(result, status, reason):
    # Formal scoring never waits for a person. Missing objective or machine
    # evidence is an evaluation-environment failure with no model score.
    result.update(status='infrastructure_error', score=None, passed=None, unresolved=[],
                  infrastructure_error_reason=reason)


def score(task, submission, result, receipt_path, command, pinned_model, *,
          preflight_only=False, awaiting_rebuild=False):
    result.update(score=None, passed=None, validation_only=True, formal_eligible=False)
    try:
        checklist_path, checklist, full = load_protocol(task/'tests')
    except (OSError, ValueError, KeyError, TypeError) as exc:
        pending(result, 'infrastructure_error', f'Organizer fact/checklist validation: {exc}')
        return
    result['review_protocol'] = dict(checklist_version=checklist['version'],
                                     checklist_sha256=digest(checklist_path),
                                     visual_reference=checklist['reference'])
    metrics = result['objective_metrics']
    measured = {key: {k: row[k] for k in ('value', 'evidence')}
                for key, row in metrics.get('sprite_objective', {}).items()
                if key in OBJECTIVE_WEIGHTS and type(row.get('value')) is bool}
    result['judge_results'] = aggregate(full, measured)
    if awaiting_rebuild:
        # Internal Docker pass: no browser key, replay output or judge receipt is mounted yet.
        if '20-Q-mix' not in measured or '20-Q-rebuild' not in metrics['sprite_objective']:
            pending(result, 'infrastructure_error', 'Missing initial Sprite measurements')
        else:
            result.update(status='pending_evidence_incomplete')
        return
    if (preflight_only or receipt_path is None) and measured.keys() != OBJECTIVE_WEIGHTS.keys():
        pending(result, 'infrastructure_error', 'Missing one or more Sprite host measurements')
        return
    if preflight_only:
        result.update(status='pending_content_review')
        return
    if receipt_path is None and not command:
        pending(result, 'infrastructure_error', 'Automatic machine review service or bound receipt unavailable')
        return
    expected = bindings(task, submission, checklist_path)
    model = pinned_model or MODEL
    try:
        if receipt_path is not None:
            if receipt_path.resolve().is_relative_to(submission.resolve()):
                raise ValueError('Host review must be outside the submission')
            receipt = read(receipt_path)
        else:
            if model != MODEL:
                raise ValueError('Unexpected configured Judge model')
            request = dict(bindings=expected, submission=str(submission), task_directory=str(task),
                           model=model, thinkingLevel='HIGH', temperature=0, votes=1, judge_policy=POLICY,
                           objective_metrics=metrics, checklist=checklist)
            run = subprocess.run(shlex.split(command, posix=True), input=json.dumps(request),
                                 capture_output=True, text=True, timeout=480, check=True)
            receipt = json.loads(run.stdout, object_pairs_hook=unique_object)
        metadata = machine_metadata(receipt)
        if receipt.get('bindings') != expected or bindings(task, submission, checklist_path) != expected:
            raise ValueError('Host review does not bind the current submission and checklist')
        observed = cited_observations(receipt)
        reviewed = aggregate(checklist, observed)  # Reject any attempted scores for objective items.
    except (OSError, ValueError, AttributeError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        pending(result, 'infrastructure_error', 'Review unavailable or invalid: '+type(exc).__name__)
        return
    binary = aggregate(full, {**observed, **measured})
    result['judge_results'] = binary
    result['review_protocol']['receipt_metadata'] = metadata
    if not reviewed['complete'] or not binary['complete']:
        pending(result, 'infrastructure_error', 'One or more reviewer observations or host measurements are missing')
        return
    value = total_score('20', metrics, binary, {}, {})
    if not math.isfinite(value) or not 0 <= value <= 100.000001:
        raise ValueError('Invalid reviewed score')
    result.update(score=min(value, 100), status='completed', validation_only=metadata['validation_only'], unresolved=[])

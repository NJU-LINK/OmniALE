"""Score fresh deliveries with an out-of-container, hash-bound content review."""
import hashlib
import json
import math
import runpy
import re
import shlex
import subprocess


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique_object)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def bindings(task, submission, checklist):
    files = {}
    for path in sorted(submission.rglob('*')):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError('Unexpected entry in sealed submission')
        if path.is_file():
            files[path.relative_to(submission).as_posix()] = digest(path)
    return dict(task_id=task.name, files=files, checklist_sha256=digest(checklist))


MODEL = 'gemini-helium'
CASE = '12'
ITEM_COUNT = 7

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


def score(task, submission, result, receipt_path, command, pinned_model, *, preflight_only=False):
    result.update(score=None, passed=None, validation_only=True, formal_eligible=False)
    if result.get('evaluation_errors') or result.get('status') in ('evaluation_error', 'infrastructure_error'):
        result.update(status='infrastructure_error')
        return
    tests = task/'tests'
    metrics = result['objective_metrics']
    points = metrics['caption_objective_points']
    if type(points) not in (int, float) or not math.isfinite(points) or not 0 <= points <= 90:
        raise ValueError('Invalid objective caption subtotal')
    if (metrics.get('preview_verified') is False and metrics.get('single_usable_format') in ('ass', 'srt')
            and points <= 40):
        result.update(score=points, status='completed', unresolved=[])
        return
    if metrics.get('preview_verified') is not True:
        result.update(status='infrastructure_error', score=None, passed=None, unresolved=[],
                      infrastructure_error_reason='Missing isolated preview verification')
        return
    checklist_path = tests/'judge_prompts/checklist.json'
    checklist = read(checklist_path)
    items = checklist['items']
    validate_profile(checklist)
    if (read(tests/'legacy_rubric.json')['case_number'] != CASE
            or len(items) != ITEM_COUNT or len({item['id'] for item in items}) != ITEM_COUNT
            or any(not item['id'].startswith(CASE+'-') for item in items)
            or sum(item['weight'] for item in items if item.get('score_group') == 'readability') != 10):
        raise ValueError('Unexpected meeting checklist or readability maximum')
    result['review_protocol'] = dict(checklist_sha256=digest(checklist_path))
    if preflight_only:
        result.update(status='pending_content_review')
        return
    if receipt_path is None and not command:
        result.update(status='infrastructure_error', score=None, passed=None, unresolved=[],
                      infrastructure_error_reason='Automatic machine review service or bound receipt unavailable')
        return
    expected = bindings(task, submission, checklist_path)
    try:
        if receipt_path is not None:
            if receipt_path.resolve().is_relative_to(submission.resolve()):
                raise ValueError('Review inside submission')
            receipt = read(receipt_path)
        else:
            if pinned_model and pinned_model != MODEL:
                raise ValueError('Unexpected configured Judge model')
            request = dict(bindings=expected, submission=str(submission), task_directory=str(task),
                           model=MODEL, thinkingLevel='HIGH', temperature=0, votes=1, judge_policy=POLICY,
                           objective_metrics=metrics, checklist=checklist)
            run = subprocess.run(shlex.split(command), input=json.dumps(request), capture_output=True,
                                 text=True, timeout=480, check=True)
            receipt = json.loads(run.stdout, object_pairs_hook=unique_object)
        metadata = machine_metadata(receipt)
        if receipt.get('bindings') != expected or bindings(task, submission, checklist_path) != expected:
            raise ValueError('Stale submission or checklist')
        legacy = runpy.run_path(str(tests/'binary_review.py'))
        binary = legacy['aggregate'](checklist, cited_observations(receipt))
    except (OSError, ValueError, AttributeError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        result.update(status='infrastructure_error', score=None, passed=None, unresolved=[],
                      infrastructure_error_reason='Review unavailable or invalid: '+type(exc).__name__)
        return
    result['review_protocol']['receipt_metadata'] = metadata
    result['judge_results'] = binary
    if not binary['complete']:
        result.update(status='infrastructure_error', score=None, passed=None, unresolved=[],
                      infrastructure_error_reason='Automatic machine review returned incomplete evidence')
        return
    value = legacy['total_score'](CASE, metrics, binary, {'caption_objective_points': points}, {})
    if not math.isfinite(value) or not 0 <= value <= 100.000001:
        raise ValueError('Invalid reviewed score')
    result.update(score=min(value, 100), status='completed', validation_only=metadata['validation_only'], unresolved=[])

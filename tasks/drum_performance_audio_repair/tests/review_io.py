"""Hash-bound observations and Layer 0 compliance; no task-level Pass threshold."""
import argparse
from contextlib import contextmanager
import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import signal
import threading

from delivery_checks import (
    HERE, REGIONS, CandidateError, InfrastructureError, ReviewError, check,
)
from delivery_checks import strict_json as load

TASK_ID = 'drum_performance_audio_repair'
JUDGE_UNITS = tuple(f'{region}_quality' for region in REGIONS)
FORMER_JUDGE_UNITS = (*JUDGE_UNITS, *(f'{region}_blend' for region in REGIONS))
LEGACY_JUDGE_UNITS = (*FORMER_JUDGE_UNITS, *(f'{region}_hits' for region in REGIONS))


def dump(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')


def hashes(root):
    root = root.resolve()
    result = {}
    for path in sorted(root.rglob('*')):
        if path.is_file():
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                raise CandidateError('Submission link escapes the submitted directory')
            with path.open('rb') as stream:
                result[path.relative_to(root).as_posix()] = hashlib.file_digest(stream, 'sha256').hexdigest()
    return result


def arguments(extra=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--submission', type=Path, required=True)
    parser.add_argument('--materials', type=Path, default=Path('/workspace/materials'),
                        help='Organizer directory containing the manifest-verified original drum inputs')
    parser.add_argument('--review', type=Path, help='Independent Helium observations; see rubric-notes.md')
    parser.add_argument('--historical-judge-review', action='store_true',
                        help='Import an archived receipt without current run metadata; mark it historical')
    parser.add_argument('--gate-review', type=Path, help='Independent native/integrity evidence; see hard-gates.json and gate-review.schema.json')
    parser.add_argument('--output', type=Path, default=Path('eval_result.json'))
    parser.add_argument('--ffprobe', default=os.environ.get('FFPROBE_BIN') or shutil.which('ffprobe'))
    parser.add_argument('--ffmpeg', default=os.environ.get('FFMPEG_BIN') or shutil.which('ffmpeg'))
    parser.add_argument('--tool-timeout', type=int, default=120)
    parser.add_argument('--infrastructure-attempts', type=int, choices=[1, 2, 3], default=3)
    parser.add_argument('--evaluator-timeout', type=int, default=1800,
                        help='Whole evaluator deadline in the canonical Linux runtime')
    if extra:
        extra(parser)
    args = parser.parse_args()
    args.submission = args.submission.resolve()
    if not args.materials.is_dir():
        for candidate in (
            Path('/workspace/materials'),
            Path(f'/srv/omniale-staged/{TASK_ID}/materials'),
            Path(f'/srv/omniale-staged/{TASK_ID}/input'),
            HERE.parent / 'environment/materials',
        ):
            if candidate.is_dir():
                args.materials = candidate
                break
    if getattr(args, 'ffmpeg_dir', None) is not None:
        args.ffmpeg = str(args.ffmpeg_dir / ('ffmpeg.exe' if os.name == 'nt' else 'ffmpeg'))
        args.ffprobe = str(args.ffmpeg_dir / ('ffprobe.exe' if os.name == 'nt' else 'ffprobe'))
    if args.output.resolve().is_relative_to(args.submission):
        parser.error('Result must be outside the submission')
    if min(args.tool_timeout, args.evaluator_timeout) <= 0:
        parser.error('Timeouts must be positive')
    return args


def validate_judge_run(run, legacy_spots=False):
    if not isinstance(run, dict):
        raise ReviewError('The review is missing its Helium run receipt')
    if (run.get('protocol_version') != 'helium-single-round-v1'
            or run.get('thinking_level') != 'HIGH'
            or type(run.get('rounds')) is not int or run['rounds'] != 1
            or run.get('aggregation') != 'single_round'):
        raise ReviewError('Expected a single HIGH round of Helium review')
    units = run.get('units')
    expected = (REGIONS,) if legacy_spots else (JUDGE_UNITS, FORMER_JUDGE_UNITS, LEGACY_JUDGE_UNITS)
    if (not isinstance(units, list) or any(not isinstance(unit, dict) for unit in units)
            or sorted(str(unit.get('id')) for unit in units) not in [sorted(ids) for ids in expected]):
        raise ReviewError('Expected one receipt per review unit: ' + ', '.join(expected[0]))
    for unit in units:
        if type(unit.get('round')) is not int or unit['round'] != 1:
            raise ReviewError('Each unit must have exactly one scored round')
        config = unit.get('request_config')
        if (not isinstance(config, dict)
                or set(config) - {'thinkingConfig', 'candidateCount', 'responseMimeType', 'maxOutputTokens'}
                or config.get('thinkingConfig') != {'thinkingLevel': 'HIGH'}
                or type(config.get('candidateCount')) is not int or config['candidateCount'] != 1
                or config.get('responseMimeType') != 'application/json'):
            raise ReviewError('Unexpected generation config in the Helium request receipt')
        if 'maxOutputTokens' in config and (type(config['maxOutputTokens']) is not int or config['maxOutputTokens'] < 1):
            raise ReviewError('Invalid maxOutputTokens in the Helium request receipt')
        if unit.get('reported_model_version') != 'gemini-helium':
            raise ReviewError('Expected reported_model_version gemini-helium')
        for key in ('request_sha256', 'response_sha256'):
            digest = unit.get(key)
            if not isinstance(digest, str) or len(digest) != 64 or set(digest) - set('0123456789abcdef'):
                raise ReviewError('Expected recorded SHA-256 for ' + key)
    return run


def independent_review(args, manifest):
    if args.review is None:
        return {}
    try:
        path = args.review.resolve()
        if path.is_relative_to(args.submission):
            raise ReviewError('Independent review must be outside the submission')
        review = load(path)
        if review.get('task_id') != TASK_ID or review.get('submission_files_sha256') != manifest:
            raise ReviewError('Review is not bound to these exact submission files')
        if review.get('requested_model') != 'gemini-helium':
            raise ReviewError('Expected gemini-helium review')
        if not isinstance(review.get('reviewer_identity'), str) or not review['reviewer_identity'].strip():
            raise ReviewError('Reviewer identity is required')
        if not isinstance(review.get('payload'), dict):
            raise ReviewError('Review payload must be an object')
        run = review.get('judge_run')
        archived = getattr(args, 'historical_judge_review', False) or getattr(args, 'legacy_review', False)
        legacy_spots = 'spots' in review['payload']
        if legacy_spots and not archived:
            raise ReviewError('Use --historical-judge-review for an older per-spot review')
        if archived and run is None:
            args.judge_execution = {'status': 'historical_unverified'}
        else:
            args.judge_execution = validate_judge_run(run, legacy_spots=legacy_spots)
            if legacy_spots:
                args.judge_execution = {**args.judge_execution, 'status': 'historical_recorded'}
        return review['payload']
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise ReviewError(str(exc)) from exc


def finite(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('Expected a finite number')
    return value


def binary(value, maximum=1):
    if type(value) is not int or value not in (0, maximum):
        raise ValueError('Expected an explicit binary item, not a missing judgment')
    return value


def preflight(args):
    contract = load(HERE / 'delivery-contract.json')['delivery']
    return check(args.submission, contract, args.ffprobe,
                 ffmpeg=args.ffmpeg, timeout=args.tool_timeout, attempts=args.infrastructure_attempts,
                 materials=args.materials)


def native_gates(args, manifest):
    """Read optional, submission-bound independent inspection evidence."""
    expected = load(HERE / 'hard-gates.json')['independent_gates']
    observations = {}
    review = None
    if args.gate_review is not None:
        path = args.gate_review.resolve()
        if path.is_relative_to(args.submission):
            raise ReviewError('Gate review must be outside the candidate submission')
        try:
            review = load(path)
            if review['task_id'] != TASK_ID or review['submission_files_sha256'] != manifest:
                raise ReviewError('Gate evidence belongs to different submitted files')
            if not isinstance(review.get('inspector'), str) or not review['inspector'].strip():
                raise ReviewError('Independent inspector identity is required')
            timestamp = datetime.datetime.fromisoformat(review['reviewed_at'].replace('Z', '+00:00'))
            if timestamp.tzinfo is None:
                raise ReviewError('Review timestamp must include its timezone')
            rows = review['gates']
            if not isinstance(rows, list) or len({r['id'] for r in rows}) != len(rows):
                raise ReviewError('Independent gate IDs must be unique')
            allowed = {r['id'] for r in expected}
            if any(r['id'] not in allowed for r in rows):
                raise ReviewError('Unknown independent gate ID')
            for row in rows:
                if row['status'] not in ['pass', 'fail', 'not_checked']:
                    raise ReviewError('Gate status must be pass, fail, or not_checked')
                if not isinstance(row.get('reason'), str) or not row['reason'].strip():
                    raise ReviewError('Every independent gate requires a reason')
                if row['status'] != 'not_checked':
                    artifacts = row.get('evidence')
                    if not isinstance(artifacts, list) or not artifacts:
                        raise ReviewError('Confirmed outcomes require actual evidence artifacts')
                    for artifact in artifacts:
                        name = artifact['artifact_path']
                        if not isinstance(name, str) or '\\' in name or ':' in name or any(p in ['', '.', '..'] for p in name.split('/')):
                            raise ReviewError('Evidence paths must be review-relative POSIX file paths')
                        target = (path.parent / name).resolve()
                        if not target.is_relative_to(path.parent) or not target.is_file():
                            raise ReviewError('Missing/outside independent evidence artifact')
                        if target.is_relative_to(args.submission.resolve()):
                            raise ReviewError('Independent gate evidence cannot come from candidate submission files')
                        if not isinstance(artifact.get('description'), str) or not artifact['description'].strip():
                            raise ReviewError('Evidence artifact description is required')
                        with target.open('rb') as stream:
                            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                        if artifact['sha256'] != digest:
                            raise ReviewError('Independent evidence artifact hash mismatch')
                observations[row['id']] = row
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ReviewError(str(exc)) from exc
    result = []
    for spec in expected:
        if spec.get('covered_by_preflight'):
            continue
        row = observations.get(spec['id'])
        if row is None or row['status'] == 'not_checked':
            result.append({'check': spec['id'], 'status': 'not_checked', 'critical': False,
                           'detail': spec['criterion'] if row is None else row,
                           'source': 'independent_gate_review'})
        else:
            status = 'ok' if row['status'] == 'pass' else 'fail'
            result.append({'check': spec['id'], 'status': status, 'critical': True,
                           'detail': row, 'source': 'independent_gate_review'})
    return result


def gate_state(checks):
    rows = (checks or {}).get('checks', [])
    critical_rows = [row for row in rows if row.get('critical', True)]
    if any(row['status'] == 'fail' for row in critical_rows):
        return 'failed', 0
    if any(row['status'] == 'infrastructure_error' for row in critical_rows):
        return 'infrastructure_error', None
    if not rows or any(row['status'] == 'pending' for row in critical_rows):
        return 'pending', None
    return 'passed', 1


def independent_review_status(checks):
    rows = [row for row in (checks or {}).get('checks', [])
            if row.get('source') == 'independent_gate_review']
    statuses = {row['status'] for row in rows}
    if 'invalid' in statuses:
        return 'invalid'
    if 'fail' in statuses:
        return 'failed'
    if statuses == {'ok'}:
        return 'passed'
    if 'ok' in statuses:
        return 'partial'
    return 'not_checked'


def finish(args, manifest, components, details=None, checks=None, error=None):
    changed = False
    if manifest is not None:
        try:
            changed = hashes(args.submission) != manifest
        except (OSError, CandidateError):
            changed = True
    if changed:
        checks = {'checks': [*((checks or {}).get('checks', [])),
                    {'check': 'submission_unchanged', 'status': 'infrastructure_error',
                     'detail': 'Submitted files changed during evaluation; no valid score.'}]}
    pending = [name for name, value in components.items() if value is None]
    raw_score = None if pending else math.fsum(components.values())
    state, multiplier = gate_state(checks)
    if changed:
        # Any earlier defect belongs to a different file state; invalidate rather
        # than preserving a zero assigned to the pre-mutation snapshot.
        status, score, state, multiplier = 'infrastructure_error', None, 'infrastructure_error', None
    elif state == 'failed':
        status, score = 'hard_gate_failed', 0
    elif state == 'infrastructure_error':
        status, score = 'infrastructure_error', None
    elif error is not None:
        status, score = error['type'], None
    elif state == 'pending' or pending:
        status, score = 'incomplete', None
    else:
        status, score = 'score_complete', raw_score
    review_status = independent_review_status(checks)
    if state == 'passed' and review_status != 'passed':
        state = 'automated_passed'
    result = {'task_id': TASK_ID, 'status': status, 'score': score, 'max_score': 100,
              'passed': None, 'compliance_multiplier': multiplier,
              'raw_score': raw_score, 'observed_subtotal': math.fsum(v for v in components.values() if v is not None),
              'components': components, 'pending': pending,
              'hard_gates': {'status': state, 'independent_review_status': review_status,
                             'checks': (checks or {}).get('checks', [])},
              'details': details or {}, 'delivery_checks': checks,
              'submission_files_sha256': manifest, 'judge_model': 'gemini-helium',
              'error': error,
              'scoring_scope': 'Automatic quality scoring with a separate independent inspection status.'}
    if getattr(args, 'judge_execution', None) is not None:
        result['details'] = {**result['details'], 'judge_execution': args.judge_execution}
    dump(args.output, result)
    return result


@contextmanager
def evaluator_deadline(seconds):
    """The canonical target is Linux; other OSes retain per-tool deadlines."""
    supported = hasattr(signal, 'setitimer') and threading.current_thread() is threading.main_thread()
    if not supported:
        yield
        return
    old_handler = signal.getsignal(signal.SIGALRM)
    def expired(*_):
        raise InfrastructureError('Whole-evaluator time limit exceeded; no candidate zero assigned')
    signal.signal(signal.SIGALRM, expired)
    previous = signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, *previous)
        signal.signal(signal.SIGALRM, old_handler)


def run_evaluation(args, evaluate):
    """Every valid evaluator invocation produces a result, including defective submissions."""
    manifest, checks = None, None
    components = {}
    try:
        with evaluator_deadline(args.evaluator_timeout):
            components = {r['id']: None for r in load(HERE / 'rubric.yaml')['components']}
            checks = preflight(args)
            state, _ = gate_state(checks)
            if state in ['failed', 'infrastructure_error']:
                return finish(args, None, components, checks=checks)
            manifest = hashes(args.submission)
            try:
                checks['checks'].extend(native_gates(args, manifest))
            except ReviewError as exc:
                checks['checks'].append({'check': 'independent_gate_receipt', 'status': 'invalid',
                                         'critical': False, 'detail': str(exc),
                                         'source': 'independent_gate_review'})
            return evaluate(args, manifest, checks)
    except CandidateError as exc:
        checks = {'checks': [*((checks or {}).get('checks', [])),
                            {'check': 'submitted_delivery', 'status': 'fail', 'detail': str(exc)}]}
        return finish(args, manifest, components, checks=checks)
    except (InfrastructureError, FileNotFoundError, PermissionError) as exc:
        checks = {'checks': [*((checks or {}).get('checks', [])),
                            {'check': 'evaluator_infrastructure', 'status': 'infrastructure_error', 'detail': str(exc)}]}
        return finish(args, manifest, components, checks=checks,
                      error={'type': 'infrastructure_error', 'message': str(exc)})
    except ReviewError as exc:
        return finish(args, manifest, components, checks=checks,
                      error={'type': 'review_error', 'message': str(exc)})
    except Exception as exc:
        # Do not turn evaluator bugs, malformed review objects or measurement errors into candidate zeros.
        return finish(args, manifest, components, checks=checks,
                      error={'type': 'evaluation_error', 'message': type(exc).__name__ + ': ' + str(exc)})

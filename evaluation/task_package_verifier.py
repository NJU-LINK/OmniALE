#!/usr/bin/env python3
"""Run a packaged OmniALE rubric from an isolated verifier."""
import argparse
from hashlib import file_digest
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tomllib

from check_delivery import evaluate, read_json


def nested_paths(a, b):
    return a.is_relative_to(b) or b.is_relative_to(a)


def write_json(path, record):
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False, allow_nan=False) + '\n', encoding='utf-8')


def run_steps(recipe, paths, tests, out, *, browser_node=False, decisions=None):
    values = {name: str(path) for name, path in paths.items()}
    values['python'] = sys.executable
    env = os.environ.copy()
    env.update({key: value.format_map(values) for key, value in recipe.get('env', {}).items()})
    env['PYTHONUTF8'] = '1'
    for step in recipe['steps']:
        argv = [word.format_map(values) for word in step['argv']]
        report = out / step['report']
        if browser_node and argv[0] == 'node':
            from website_verifier import node_command
            command = node_command(argv[1:], paths, recipe.get('env', {}), env)
        else:
            command = argv
        if decisions is not None:
            command = [*command, '--semantic-decisions', json.dumps(decisions, separators=(',', ':'))]
        job = subprocess.run(command, cwd=tests, env=env, capture_output=True, timeout=18000)
        (out / (step['report'] + '.stderr.txt')).write_bytes(job.stderr)
        if job.returncode not in step.get('success_codes', [0]):
            (out / (step['report'] + '.stdout.txt')).write_bytes(job.stdout)
            raise ValueError(f'{Path(argv[1]).name} exited with code {job.returncode}. See verifier logs.')
        if step.get('stdout', True):
            report.write_bytes(job.stdout)
        if key := step.get('stop_if_false'):
            details = read_json(report)
            if details.get(key) is False:
                return details, report.name
    return read_json(report), report.name


def execute(recipe, paths, tests, out, *, browser_node=False):
    if not recipe.get('semantic_equivalence'):
        return run_steps(recipe, paths, tests, out, browser_node=browser_node)
    from evidence_verifier import EvidenceUnavailable
    from semantic_verifier import review, quiz_candidates
    task = tests.parent.name
    manifest = submission_manifest(paths['submission'])
    details, name = run_steps(recipe, paths, tests, out, browser_node=browser_node)
    if details.get('delivery_error') or details.get('engineering_gate', True) is not True:
        return details, name
    if task in ('listening_and_score_study_guide', 'piano_score_study_site'):
        requests = quiz_candidates(task, read_json(paths['reference'] / 'answer-key.json'),
                                   details.pop('unmatched_terms', {}))
    else:
        requests = details.pop('semantic_candidates', [])
    field = recipe['score_field']
    strict = details.get('diagnostic_code_points', details.get(field))
    summary = {'strict_raw_points': strict, 'requested': len(requests), 'equivalent': [], 'mode': 'code_only'}
    if requests:
        write_json(out / 'semantic-requests.json', requests)
        try:
            decisions = review(task, requests, paths, manifest)
        except EvidenceUnavailable as exc:
            details.update(pending=[str(exc)], **{field: None})
            summary['mode'] = 'pending'
        else:
            # Only repeat the final tally, never the media replay or the site review.
            last = dict(recipe, steps=recipe['steps'][-1:])
            details, name = run_steps(last, paths, tests, out, browser_node=browser_node, decisions=decisions)
            details.pop('unmatched_terms', None)
            if details.pop('semantic_candidates', None):
                raise ValueError('Incomplete semantic adjudication')
            summary.update(mode=read_json(out / 'semantic-review.json')['mode'],
                           equivalent=[k for k,v in decisions.items() if v == 'equivalent'],
                           uncertain=[k for k,v in decisions.items() if v == 'uncertain'])
    if manifest != submission_manifest(paths['submission']):
        raise ValueError('Submission changed during semantic verification.')
    summary['final_raw_points'] = details.get(field)
    details['semantic_review'] = summary
    write_json(out / name, details)
    return details, name


def submission_manifest(submission):
    actual = {}
    for path in sorted(submission.rglob('*')):
        if path.is_file():
            with path.open('rb') as stream:
                actual[path.relative_to(submission).as_posix()] = file_digest(stream, 'sha256').hexdigest()
    return actual


def verify_evidence_manifest(inputs, submission):
    if read_json(inputs / 'submission-sha256.json') != submission_manifest(submission):
        raise ValueError('Verifier evidence does not match the submitted files.')


def validate_answer_rows(submission, template):
    expected = read_json(template)
    actual = read_json(submission / 'answers.json')
    if not isinstance(actual, dict) or actual.get('case_id') != expected['case_id'] or not isinstance(actual.get('answers'), list):
        raise ValueError('Expected the supplied case_id and an answers array.')
    work_ids = {row['question_id']: row['work_id'] for row in expected['answers']}
    seen = set()
    for row in actual['answers']:
        if not isinstance(row, dict):
            raise ValueError('Expected an answer object.')
        identifier = row.get('question_id')
        if not isinstance(identifier, str) or identifier not in work_ids or identifier in seen or row.get('work_id') != work_ids[identifier]:
            raise ValueError('Use the supplied question and work IDs once per answer.')
        if row.get('answer') is not None and not isinstance(row['answer'], str):
            raise ValueError(f'{identifier}: answer must be a string or null.')
        seen.add(identifier)


def main(task):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('submission', type=Path)
    parser.add_argument('--out', type=Path, required=True, help='New verifier output directory')
    parser.add_argument('--inputs', type=Path, help='Host-controlled scoring inputs and independent replay evidence')
    parser.add_argument('--delivery-only', action='store_true')
    parser.add_argument('--materials', type=Path, help='Trusted staged candidate materials, for supported recipes')
    args = parser.parse_args()
    tests = task / 'tests'
    reference = (tests / 'ground_truth').resolve()
    rubric = read_json(tests / 'rubric.yaml')  # JSON syntax is a subset of YAML 1.2.
    config = tomllib.loads((task / 'task.toml').read_text(encoding='utf-8'))
    submission, out = args.submission.resolve(), args.out.resolve()
    inputs = (args.inputs or tests / 'ground_truth').resolve()
    if nested_paths(out, submission) or nested_paths(inputs, submission) or nested_paths(inputs, out):
        parser.error('Use separate submission, private input and verifier output directories.')
    if args.submission.is_symlink() or (hasattr(args.submission, 'is_junction') and args.submission.is_junction()):
        parser.error('Use a direct submission directory.')
    out.mkdir(parents=True, exist_ok=False)
    pass_rule = config['pass_criteria']
    result = {'schema_version': 1, 'task_id': config['task_id'], 'rubric_version': rubric['rubric_version'],
              'status': 'pending', 'score': None, 'maximum': 100, 'passed': None,
              'pass_criteria_status': pass_rule['status'], 'checks': [], 'pending': []}
    try:
        if not submission.is_dir():
            delivery = {'checks': [{'id': 'submission', 'status': 'fail', 'detail': 'Missing submission directory'}]}
        elif any(p.is_symlink() or (hasattr(p, 'is_junction') and p.is_junction()) for p in submission.rglob('*')):
            delivery = {'checks': [{'id': 'submission_links', 'status': 'fail', 'detail': 'Linked paths in submission'}]}
        else:
            delivery = evaluate(submission, config['task_id'], rubric['delivery'])
        result['checks'] = delivery['checks']
        template_name = rubric['delivery'].get('answer_template')
        if template_name and not any(check['status'] == 'fail' for check in result['checks']):
            try:
                validate_answer_rows(submission, task / 'environment/materials' / template_name)
            except (OSError, ValueError) as exc:
                result['checks'].append({'id':'answer_rows','status':'fail','detail':str(exc)})
        if any(check['status'] == 'fail' for check in result['checks']):
            result.update(status='delivery_failed', score=0, passed=False)
        elif args.delivery_only:
            result.update(status='delivery_check_only')
        elif any(check['status'] == 'pending' for check in result['checks']):
            result['pending'].append('Verifier media inspection')
        else:
            recipe = rubric['verifier']
            materials = (args.materials or inputs / recipe.get('default_materials', 'case-root')).resolve()
            if nested_paths(materials, submission) or nested_paths(materials, out):
                raise ValueError('Use a separate, trusted materials directory.')
            prepare = recipe.get('prepare') if args.inputs is None else None
            missing = [] if prepare else [name for name in recipe['requires'] if not (inputs / name).exists()]
            missing += [f'packaged:{name}' for name in recipe.get('packaged_requires', [])
                        if not (reference / name).exists()]
            missing += [f'materials:{name}' for name in recipe.get('materials_require', [])
                        if not (materials / name).exists()]
            if missing:
                result['pending'].extend(missing)
                if recipe.get('failure_gate') and (inputs / recipe['failure_gate']).is_file():
                    if 'submission-sha256.json' not in missing:
                        verify_evidence_manifest(inputs, submission)
                        if read_json(inputs / recipe['failure_gate']).get('pass') is False:
                            result.update(status='evidence_gate_failed', score=0, passed=False, pending=[])
            else:
                if prepare:
                    from evidence_verifier import prepare_evidence, EvidenceUnavailable
                    inputs = out / 'evidence'
                    inputs.mkdir()
                    before = submission_manifest(submission)
                    try:
                        ready = prepare_evidence(prepare, task, submission, materials, inputs)
                    except EvidenceUnavailable as exc:
                        result['pending'].append(str(exc))
                        ready = None
                    if ready is False:
                        result.update(status='evidence_gate_failed', score=0, passed=False)
                        diagnostic = {'voice': 'engineering.json', 'music': 'native-replay.json',
                                      'website': 'website-gate.json',
                                      'foley': 'replay-gate.json', 'object': 'engineering-gate.json'}.get(prepare)
                        if diagnostic and (inputs / diagnostic).is_file():
                            result['evidence_file'] = 'evidence/' + diagnostic
                            gate = read_json(inputs / diagnostic)
                            result['checks'].append({'id': prepare, 'status':'fail',
                                'detail': gate.get('reason') or gate.get('failures') or 'See evidence file'})
                    elif ready is True:
                        if before != submission_manifest(submission):
                            raise ValueError('Submission changed during independent verification.')
                        write_json(inputs / 'submission-sha256.json', before)
                elif 'submission-sha256.json' in recipe['requires']:
                    verify_evidence_manifest(inputs, submission)
                if recipe.get('gate_file') and not result['pending'] and result['status'] != 'evidence_gate_failed':
                    site_pass = read_json(inputs / recipe['gate_file']).get('pass')
                    if site_pass is False:
                        result.update(status='evidence_gate_failed', score=0, passed=False)
                    elif site_pass is not True:
                        result['pending'].append('Completed website delivery gate')
                if result['pending'] or result['status'] == 'evidence_gate_failed':
                    write_json(out / 'eval_result.json', result)
                    return 1 if result['status'] == 'evidence_gate_failed' else 0
                details, report_name = execute(recipe, {'tests': tests, 'inputs': inputs, 'submission': submission, 'out': out,
                                                        'reference': reference, 'materials': materials}, tests, out, browser_node=prepare == 'website')
                result['evidence_file'] = report_name
                if 'semantic_review' in details:
                    result['semantic_review'] = details['semantic_review']
                if recipe.get('delivery_error_field') and (error := details.get(recipe['delivery_error_field'])):
                    result['checks'].append({'id': 'submission_format', 'status': 'fail', 'detail': error})
                    result.update(status='delivery_failed', score=0, passed=False)
                    write_json(out / 'eval_result.json', result)
                    return 1
                result['objective_maximum'] = rubric['metrics'].get('objective_points', rubric['metrics'].get('deterministic_points', 100))
                for key in recipe.get('failed_if_false', []):
                    if details.get(key) is False:
                        result.update(status='evidence_gate_failed', score=0, passed=False)
                        break
                else:
                    score = details.get(recipe['score_field'])
                    if score is None:
                        result['pending'].extend(details.get('pending') or ['Finalized reference, replay or adjudication evidence'])
                        diagnostic = details.get(recipe.get('diagnostic_score_field'))
                        if diagnostic is not None and details.get('engineering_gate') is True:
                            if not math.isfinite(diagnostic) or not 0 <= diagnostic <= 100:
                                raise ValueError('Diagnostic score outside [0, 100].')
                            result.update(score=diagnostic, score_kind='diagnostic', score_complete=False)
                    else:
                        if 'scale' in recipe:
                            score = round(score * recipe['scale'], 4)
                        if not math.isfinite(score) or not 0 <= score <= 100:
                            raise ValueError('Scoring command returned points outside [0, 100].')
                        if recipe.get('subtotal_only'):
                            result.update(status='objective_subtotal', objective_score=score)
                            result['pending'].append('Verifier review and case-specific production gates')
                            if recipe.get('publish_objective_points'):
                                result.update(score=score, score_kind='objective_subtotal', score_complete=False)
                        else:
                            result.update(status='scored', score=score)
                            if 'scale' in recipe:
                                result['score_complete'] = True
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        result.update(status='verifier_error', error=str(exc), score=None, passed=None)
    write_json(out / 'eval_result.json', result)
    print(json.dumps({key: result[key] for key in ('task_id', 'status', 'score', 'passed')}, ensure_ascii=False))
    return 1 if result['status'] in ('delivery_failed', 'evidence_gate_failed') else 2 if result['status'] == 'verifier_error' else 0

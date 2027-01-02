"""Run a sealed submission through the trusted host's automatic scoring path."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys

import batch_lab_judge as judge
import batch_auto_score as batch

NATIVE = {
    'concert_four_stem_separation': {'scored', 'partial_or_invalid'},
    'concert_lead_vocal_extraction': {'scored'},
    'woodwind_trio_part_remixing': {'scored'},
    'string_trio_part_remixing': {'scored'},
    'mechanical_animation_and_foley': {'evaluated'},
    'quintet_score_reconstruction': {'evaluated'},
    'race_scene_av_editing': {'completed'},
    'doubles_badminton_match_audit': {'completed'},
    'visual_speech_dub_verification': {'signed_reference_check'},
    'multichannel_acoustic_evidence': {'completed'},
}
TASKS = judge.SIGN | judge.COMMON | judge.OBJECTIVE | set(batch.TASKS) | set(NATIVE)
POLICY = 'omniale-bound-benchmark-v2'


def check_package(task):
    """Verify deployed bytes, including host-only truth, before *any* technical zero."""
    receipt = task / 'PACKAGE_RECEIPT.json'
    package = judge.read(receipt)
    files = {f['path']: f['sha256'] for f in package['files']}
    if (package['task_id'] != task.name or len(files) != len(package['files'])
            or package.get('score_weights_frozen') is not True):
        raise ValueError('Inconsistent scoring package')
    required = {'tests/evaluator.py', 'tests/rubric.yaml', 'tests/GT_FREEZE.json',
                'task.toml', 'instruction.md', 'materials.json'}
    required.update(name for name in files if name.startswith('tests/') and not
                    name.startswith(('tests/calibration_samples/', 'tests/ablation_inputs/')))
    required.update(name for name in ('environment/support/materials.lock.json',
                                      'organizer/materials.lock.json') if name in files)
    lock = judge.read(task / 'materials.json')
    truth = judge.read(task / 'tests/GT_FREEZE.json')
    if (lock['task_id'] != task.name or not lock['files'] or truth['task_id'] != task.name
            or not truth['files'] or truth['status'] not in ('reviewed', 'independently_verified')):
        raise ValueError('Missing reviewed truth or material manifest')
    for row in lock['files']:
        name = row.get('package_path', 'environment/materials/' + row['path'])
        if files.get(name) != row['sha256']:
            raise ValueError('Inconsistent material binding: ' + name)
        required.add(name)
    if task.name == 'doubles_badminton_match_audit':
        # Validate the
        # original truth separately from the current release's executable policy.
        with batch.task_modules(task / 'tests'):
            from host_preflight import check_bindings
            check_bindings(task)
    else:
        entries = truth['files']
        rows = entries.items() if isinstance(entries, dict) else ((v['path'], v) for v in entries)
        for name, item in rows:
            if files.get(name) != (item if isinstance(item, str) else item['sha256']):
                raise ValueError('Inconsistent truth binding: ' + name)
            required.add(name)
    for name in sorted(required):
        path = task / name
        if (not path.resolve().is_relative_to(task.resolve()) or not path.is_file()
                or judge.digest(path) != files.get(name)):
            raise ValueError('Host file missing or changed: ' + name)
    return judge.digest(receipt)


def check_result(task, data, accepted):
    status, score = data.get('status'), data.get('score')
    if (data.get('task_id') != task.name or data.get('evaluation_errors') or data.get('unresolved')
            or data.get('validation_only') is True or data.get('retryable') is True
            or data.get('infrastructure_error_reason') or data.get('pending')
            or any(k in data for k in ('bounds', 'score_bounds', 'score_interval',
                                        'diagnostic_score_interval', 'provisional_total'))
            or type(score) not in (int, float) or not math.isfinite(score) or not 0 <= score <= 100
            or status not in accepted | {'hard_gate_failed'}
            or (status == 'hard_gate_failed' and score != 0)
            or ('score_100' in data and data['score_100'] != score)):
        raise ValueError(data.get('error') or data.get('reason') or data.get('evaluation_errors')
                         or data.get('infrastructure_error_reason') or f'Incomplete machine score: {status}')
    if status != 'hard_gate_failed' and status != 'completed':
        data = dict(data, native_status=status, status='completed')
    return data


def native_score(task, sub, work):
    result = work / 'eval_result.json'
    cmd = [sys.executable, '-B', str(task / 'tests/evaluator.py')]
    if task.name in {'concert_four_stem_separation', 'concert_lead_vocal_extraction',
                     'string_trio_part_remixing', 'woodwind_trio_part_remixing', 'race_scene_av_editing'}:
        cmd.append('--submission')
    cmd += [str(sub), '--output', str(result)]
    if task.name == 'quintet_score_reconstruction':
        cmd += ['--artifacts', str(work / 'parts')]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1',
               OMNIALE_VARIANT_ARTIFACTS=str(work / 'variant'),
               OMNIALE_LIPREADING_REVIEW_DIR=str(work / 'lipreading'),
               GEMINI_MODEL=judge.MODEL, GEMINI_THINKING_LEVEL='HIGH', OMNIALE_JUDGE_BACKEND='gemini')
    env.pop('OMNIALE_JUDGE_COMMAND', None)
    with (work/'evaluator.log').open('wb') as log:
        proc = subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=23400 if task.name == 'mechanical_animation_and_foley' else 14400)
    data = judge.read(result)
    if proc.returncode and data.get('status') != 'infrastructure_error':
        raise ValueError('Task process failed; see evaluator.log')
    return check_result(task, data, NATIVE[task.name])


def reviewed_score(repo, task, sub, work, audit):
    initial = judge.evaluate(task, sub, work, normalize_status=False, benchmark=True)
    batch.write(work / 'objective_eval_result.json', initial)
    if initial.get('evaluation_errors') or initial.get('status') == 'infrastructure_error':
        raise ValueError(initial.get('error') or initial.get('evaluation_errors')
                         or initial.get('infrastructure_error_reason') or 'Technical preflight failed')
    if initial['status'] == 'hard_gate_failed':
        audit.update(formal_gate='technical', actual_votes=0)
        checks = initial.get('hard_checks') or initial.get('hard_gates') or []
        failed = (any(v is False for v in checks.values()) if isinstance(checks, dict)
                  else any(isinstance(c, dict) and c.get('passed') is False for c in checks))
        if not failed or initial.get('error'):
            raise ValueError('Missing evidence for technical rejection')
        return dict(initial, validation_only=False)
    metrics = initial['objective_metrics']
    if task.name in judge.OBJECTIVE:
        if metrics['objective_subtotal']['total'] != initial['score']:
            raise ValueError('Objective subtotal mismatch')
        audit.update(actual_votes=0)
        return initial
    if initial['status'] == 'completed' and judge.caption_only_result(task, initial):
        gate = ('objective_only_single_format' if task.name == 'overlapping_meeting_subtitles'
                else 'objective_only_failed_preview')
        audit.update(actual_votes=0, formal_gate=gate)
        return dict(initial, validation_only=False)
    ready = 'objective_only' if task.name in judge.SIGN | {'chroma_key_and_dialogue_separation'} else 'pending_content_review'
    if initial['status'] != ready or initial.get('score') is not None:
        raise ValueError('Unexpected technical result: ' + str(initial['status']))
    request = dict(checklist=judge.read(task / 'tests/judge_prompts/checklist.json'),
                   bindings=judge.expected_binding(task, sub), objective_metrics=metrics)
    receipt = judge.generate(repo, task, sub, work, request, benchmark=True)
    judge.validate_receipt(task, sub, receipt, benchmark=True)
    path = work.parent / 'content_review.json'
    batch.write(path, receipt)
    audit.update(receipt_sha256=judge.digest(path), model=receipt['model'],
                 thinkingLevel=receipt['thinkingLevel'], actual_votes=receipt['actual_votes'],
                 judge_policy=receipt['judge_policy'], evidence_sha256=receipt['evidence_sha256'])
    final = judge.evaluate(task, sub, work, path, benchmark=True)
    if (final.get('status') != 'completed' or final.get('validation_only') is not False
            or judge.digest(path) != audit['receipt_sha256']):
        raise ValueError(final.get('error') or final.get('infrastructure_error_reason')
                         or final.get('evaluation_errors') or 'Incomplete task score')
    evidence = final['judge_results']
    if task.name in judge.SIGN:
        if final.get('review_status') != 'machine_benchmark' or evidence != receipt['segments']:
            raise ValueError('Listening evidence mismatch')
    elif task.name == 'chroma_key_and_dialogue_separation':
        if evidence['answers'] != receipt['binary_observations'] or not evidence['complete']:
            raise ValueError('Keying evidence mismatch')
    elif evidence.get('complete') is not True:
        raise ValueError('Incomplete content evidence')
    return final


def run(repo, task, sub, out):
    audit = dict(task_id=task.name, benchmark_policy=POLICY, passed=None,
                 formal_eligible=False, validation_only=False)
    work = out / 'work'
    try:
        work.mkdir(mode=0o700)
        audit['package_sha256'] = check_package(task)
        files = judge.submission_files(sub)
        audit['submission_sha256'] = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
        if task.name in NATIVE:
            final = native_score(task, sub, work)
        elif task.name in batch.TASKS:
            final = batch.run(repo, task, sub, work, benchmark=True)
            if final.get('status') == 'infrastructure_error':
                return dict(audit, status='infrastructure_error', score=None,
                            retryable=final.get('retryable') is not False,
                            source_status=final.get('source_status'),
                            error=final.get('error') or final.get('reason') or 'Batch scoring failed')
            if final.get('status') == 'completed':
                if (final.get('validation_only') is not False
                        or judge.digest(work / 'content_review.json') != final.get('receipt_sha256')):
                    raise ValueError('Unbound batch score')
        else:
            final = reviewed_score(repo, task, sub, work, audit)
        final = check_result(task, final, {'completed'})
        if judge.submission_files(sub) != files or check_package(task) != audit['package_sha256']:
            raise ValueError('Submission or package changed during scoring')
        report = {**final, **audit, "formal_eligible": True, "retryable": False}
        json.dumps(report, allow_nan=False)
        return report
    except Exception as exc:
        return dict(audit, status='infrastructure_error', score=None, retryable=True,
                    error=f'{type(exc).__name__}: {exc}'[:1500])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--task', choices=sorted(TASKS), required=True)
    parser.add_argument('--submission', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True, help='New private directory for one submission')
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    sub, out = args.submission.resolve(), args.output.resolve()
    if not sub.is_dir() or args.submission.is_symlink() or sub.is_relative_to(repo / 'tasks'):
        parser.error('Expected a sealed submission outside tasks/')
    if out.is_relative_to(repo) or out.is_relative_to(sub) or out.exists():
        parser.error('Use a new output directory outside the repository and submission')
    out.mkdir(parents=True, mode=0o700)
    report = run(repo, repo / 'tasks' / args.task, sub, out)
    batch.write(out / 'eval_result.json', report)
    print(json.dumps({k:report.get(k) for k in ('task_id','status','score','formal_eligible','error')}))
    return 2 if report['status'] == 'infrastructure_error' else 0


if __name__ == '__main__':
    raise SystemExit(main())

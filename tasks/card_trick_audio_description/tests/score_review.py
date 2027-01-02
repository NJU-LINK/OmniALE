"""Score fresh deliveries with an out-of-container, hash-bound content review."""
import hashlib
import json
import math
from pathlib import Path
import runpy
import shlex
import subprocess


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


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


def score(task, submission, result, receipt_path, command, pinned_model):
    tests=task/'tests'
    rubric=read(tests/'legacy_rubric.json')
    case=rubric.get('case_number')
    if isinstance(case,int):
        case=f'{case:02}'
    metrics=result['objective_metrics']
    if case in ('05','15'):
        subtotal=metrics.get('objective_subtotal')
        if subtotal is not None:
            result.update(score=subtotal['total'], status='completed')
        else:
            result.update(status='infrastructure_error', score=None,
                          error='Missing automatic objective score')
        return
    if case not in {'01','04','06','08','10','12','19','20'}:
        result.update(status='infrastructure_error', score=None,
                      error='No automatic scoring path for this task')
        return
    checklist_path=tests/'judge_prompts/checklist.json'
    if receipt_path is None and not command:
        result.update(status='infrastructure_error', score=None,
                      error='Missing machine review receipt or judge command')
        return
    expected=bindings(task,submission,checklist_path)
    if receipt_path is not None:
        if receipt_path.resolve().is_relative_to(submission.resolve()):
            raise ValueError('The host review must be outside the submitted files')
        receipt=read(receipt_path)
    else:
        pinned_model = pinned_model or 'gemini-helium'
        if pinned_model != 'gemini-helium':
            raise ValueError('This task requires gemini-helium for model review')
        request=dict(bindings=expected,submission=str(submission),task_directory=str(task),
                     model=pinned_model,thinkingLevel='HIGH',temperature=0,objective_metrics=metrics,
                     checklist=read(checklist_path))
        run=subprocess.run(shlex.split(command),input=json.dumps(request),capture_output=True,
                           text=True,timeout=480,check=True)
        receipt=json.loads(run.stdout)
        if receipt.get('model')!=pinned_model:
            raise ValueError('The returned model version does not match the configured Judge')
    # Formal review must be a single pinned machine receipt. Human review files
    # are intentionally rejected so this entry can never wait for adjudication.
    if (not isinstance(receipt, dict)
            or receipt.get('model') != 'gemini-helium'
            or receipt.get('thinkingLevel') != 'HIGH'
            or any(type(receipt.get(k)) is not int or receipt[k] != 1
                   for k in ('actual_votes', 'votes'))):
        raise ValueError('Expected exactly one gemini-helium HIGH machine review')
    validation_only=validation_scope(receipt)
    if receipt.get('bindings')!=expected or bindings(task,submission,checklist_path)!=expected:
        raise ValueError('The host review does not bind the submitted files and checklist')
    legacy=runpy.run_path(str(tests/'binary_review.py'))
    observations=receipt.get('binary_observations')
    checklist=read(checklist_path)
    if 'model' in receipt:
        required={item['id'] for item in checklist.get('items',[])
                  if item.get('executor')=='objective' or item['id'].endswith('-process-reproducible')}
        if required:
            record=receipt.get('host_record')
            rows=record.get('observations') if isinstance(record,dict) else None
            if (not isinstance(rows,dict) or record.get('bindings')!=expected or set(rows)!=required
                    or not isinstance(observations,dict)
                    or any(not isinstance(rows[k],dict) or not isinstance(observations.get(k),dict) or
                           any(rows[k].get(field)!=observations[k].get(field) for field in ('value','evidence'))
                           for k in required)):
                result.update(status='infrastructure_error',score=None,
                              error='Machine receipt is missing host observations: '+','.join(sorted(required)))
                return
    binary=legacy['aggregate'](checklist,observations)
    result['judge_results']=binary
    if not binary['complete']:
        result.update(status='infrastructure_error', score=None,
                      error='Machine review receipt is incomplete')
        return
    if case=='01':
        import sys
        sys.path.insert(0,str(tests))
        try:
            fun=runpy.run_path(str(tests/'evaluator_legacy.py'))['score_cooking_review']
        finally:
            sys.path.pop(0)
        value=fun(result,binary,receipt.get('observations',{}))
    else:
        objective={}
        if case in ('12','19'):
            objective['caption_objective_points']=metrics['caption_objective_points']
        if case=='06':
            navigation=metrics['evidence_validation']['localized_navigation']
            objective['navigation']=sum(x['localized_navigation'] for x in navigation)/len(navigation)
        verified={}
        value=legacy['total_score'](case,metrics,binary,objective,verified)
        metrics.update(verified)
    if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=100.000001:
        raise ValueError('Invalid reviewed score')
    result.update(score=min(value,100),status='completed',validation_only=validation_only,
                  formal_eligible=False,unresolved=[])

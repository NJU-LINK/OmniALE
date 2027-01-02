"""Score-only admission entry; legacy score formulas and evidence remain host-only."""
import argparse,json,subprocess,math,tomllib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def main():
 cli=argparse.ArgumentParser()
 cli.add_argument('submission',type=Path)
 cli.add_argument('--output',type=Path,default=Path('eval_result.json'))
 cli.add_argument('--timeout',type=int,default=13800)
 cli.add_argument('--content-review',type=Path)
 cli.add_argument('--certified-review',type=Path,help='Use --content-review for a sampled review receipt')
 cli.add_argument('--judge-artifacts',type=Path)
 args=cli.parse_args()
 if args.certified_review is not None:cli.error('Legacy certified receipts are superseded by --content-review for 03A.')
 if args.output.resolve().is_relative_to(args.submission.resolve()):cli.error('Evaluation output must be outside the submission.')
 if not 1<=args.timeout<=13800:cli.error('Timeout must be between 1 and 13800 seconds.')
 meta=tomllib.loads((ROOT/'task.toml').read_text())
 result={'task_id':meta['task_id'],'score':None,'passed':None,'pass_policy':'not_defined_per_specification','status':'infrastructure_error','hard_gates':[],'objective_metrics':{},'judge_results':None}
 args.output.parent.mkdir(parents=True,exist_ok=True)
 try:
  # The official wrapper already isolates this process and enforces its timeout.
  # Only measure this submission. The legacy CLI can look up historical reviews.
  from evaluator_legacy import inspect
  old=inspect(args.submission.resolve())
  result.update(old)
  history={k:result.pop(k) for k in list(result) if k in ('passed','development_passed','formal_pass','formal_container_pass','formal_eligible')}
  gates=old.get('hard_checks',[])
  result.update(task_id=meta['task_id'],passed=None,pass_policy='not_defined_per_specification',
                hard_gates=gates,legacy_diagnostics=history)
  if old.get('evaluation_errors') or old.get('status') in ('evaluation_error','infrastructure_error'):
   result.update(status='infrastructure_error',score=None)
  elif old.get('status') in ('hard_gate_failed','invalid_submission','invalid') or any(
       gate.get('passed') is False for gate in gates):
   result.update(score=0.0,status='hard_gate_failed')
  elif result.get('status')in ('pending_content_review','needs_automatic_review'):
   from sports_review import score as score_sampled
   artifacts=args.judge_artifacts or args.output.with_suffix('.review')
   if artifacts.resolve().is_relative_to(args.submission.resolve()):
    raise ValueError('Judge artifacts must be outside submission')
   score_sampled(ROOT,args.submission.resolve(),result,artifacts.resolve(),args.content_review)
  score=result.get('score')
  if score is not None and (type(score) not in (int,float) or not math.isfinite(score) or not 0<=score<=100):
   raise ValueError('Invalid score')
 except (ImportError,OSError,ValueError,KeyError,TypeError,RuntimeError,subprocess.SubprocessError) as exc:
  result.update(status='infrastructure_error',score=None,error=f'{type(exc).__name__}: {str(exc)[:450]}',
                unresolved=[], infrastructure_error_reason='Host measurements or complete automatic Judge response unavailable.')
 if result['status'] != 'completed':
  eligible = result['status']=='hard_gate_failed' and result['score']==0
  result.update(formal_eligible=eligible,validation_only=not eligible)
 if result.get('status') != 'completed':
  result['unresolved'] = []
 args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
 print(json.dumps({k:result.get(k) for k in ('task_id','status','score','passed')}))
if __name__=='__main__':main()
else:
 # Existing calibration scripts retain their imported scoring helpers.
 import runpy
 for key,value in runpy.run_path(str(ROOT/'tests/evaluator_legacy.py')).items():
  if not key.startswith('__'):globals().setdefault(key,value)

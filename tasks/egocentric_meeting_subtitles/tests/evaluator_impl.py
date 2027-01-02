"""Score-only admission entry; legacy score formulas and evidence remain host-only."""
import argparse,json,subprocess,sys,tempfile,os,math,tomllib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def main():
 cli=argparse.ArgumentParser()
 cli.add_argument('submission',type=Path,nargs='?')
 cli.add_argument('--submission',dest='named_submission',type=Path)
 cli.add_argument('--output','--report',type=Path,default=Path('eval_result.json'))
 cli.add_argument('--timeout',type=int,default=900)
 cli.add_argument('--content-review',type=Path)
 cli.add_argument('--preflight-only',action='store_true')
 args,extra=cli.parse_known_args()
 if (args.submission is None)==(args.named_submission is None):cli.error('Supply one submission directory')
 args.submission=args.submission or args.named_submission
 if args.output.resolve().is_relative_to(args.submission.resolve()):cli.error('Evaluation output must be outside the submission.')
 if not 1<=args.timeout<=900:cli.error('Timeout must be between 1 and 900 seconds.')
 meta=tomllib.loads((ROOT/'task.toml').read_text())
 result={'task_id':meta['task_id'],'score':None,'passed':None,'pass_policy':'not_defined_per_specification','status':'infrastructure_error','hard_gates':[],'objective_metrics':{},'judge_results':None}
 args.output.parent.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory(prefix='eval-',dir=args.output.parent) as folder:
  report=Path(folder)/'raw.json'
  try:
   run=subprocess.run([sys.executable,str(ROOT/'tests/evaluator_legacy.py'),str(args.submission.resolve()),'--output',str(report),*extra],capture_output=True,text=True,timeout=args.timeout,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','TMPDIR':folder})
   if run.returncode or not report.is_file():
    result['error']=(run.stderr or run.stdout or 'Missing evaluator output')[-4000:]
   else:
    old=json.loads(report.read_text());result.update(old)
    history={k:result.pop(k) for k in list(result) if k in ('passed','development_passed','formal_pass','formal_container_pass','formal_eligible')}
    gates=old.get('hard_gates',old.get('hard_checks',old.get('checks',[])))
    result.update(task_id=meta['task_id'],passed=None,pass_policy='not_defined_per_specification',hard_gates=gates,legacy_diagnostics=history)
    failed=old.get('status') in ('hard_gate_failed','invalid_submission','invalid')
    if isinstance(gates,dict):failed=failed or any(v is False for v in gates.values())
    elif isinstance(gates,list):failed=failed or any(isinstance(v,dict) and v.get('passed') is False for v in gates)
    if failed:result.update(score=0.0,status='hard_gate_failed')
    if old.get('status') in ('evaluation_error','infrastructure_error') or result.get('evaluation_errors'):
     result.update(status='infrastructure_error',score=None)
     result['candidate_gate_failures']=[g for g in gates if isinstance(g,dict) and g.get('passed') is False] if isinstance(gates,list) else []
    if result.get('status')in ('pending_content_review','needs_automatic_review'):
     import runpy
     adapters=(ROOT/'tests/score_review.py',)
     adapter=next((path for path in adapters if path.is_file()),None)
     if adapter is not None:
      try:
       runpy.run_path(str(adapter))['score'](ROOT,args.submission.resolve(),result,args.content_review,
                                           os.getenv('OMNIALE_JUDGE_COMMAND'),os.getenv('OMNIALE_JUDGE_MODEL'),
                                           preflight_only=args.preflight_only)
      except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:
       result.update(status='infrastructure_error',score=None,error=str(exc)[:800])
    score=result.get('score')
    if score is not None and (type(score) not in (int,float) or not math.isfinite(score) or not 0<=score<=100):raise ValueError('Invalid score')
  except subprocess.TimeoutExpired:result.update(status='infrastructure_error',error='Evaluator timeout; do not record as a model zero.')
  except (OSError,ValueError) as e:result.update(status='infrastructure_error',score=None,error=str(e))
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

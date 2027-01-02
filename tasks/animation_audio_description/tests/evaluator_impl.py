"""Score-only admission entry; legacy score formulas and evidence remain host-only."""
import argparse,json,subprocess,sys,tempfile,os,math,tomllib
from score_review import score as score_review
from pathlib import Path
import playback_receipt
ROOT=Path(__file__).resolve().parents[1]
def main():
 cli=argparse.ArgumentParser()
 cli.add_argument('submission',type=Path,nargs='?')
 cli.add_argument('--submission',dest='named_submission',type=Path)
 cli.add_argument('--output','--report',type=Path,default=Path('eval_result.json'))
 cli.add_argument('--timeout',type=int,default=900)
 cli.add_argument('--content-review',type=Path)
 cli.add_argument('--playback-receipt', type=Path, default=os.getenv('OMNIALE_SPRITE_RECEIPT'))
 cli.add_argument('--playback-key-file', type=Path, default=os.getenv('OMNIALE_SPRITE_KEY_FILE'))
 cli.add_argument('--preflight-only',action='store_true')
 args,extra=cli.parse_known_args()
 if (args.submission is None)==(args.named_submission is None):cli.error('Supply exactly one submission directory.')
 args.submission=args.submission or args.named_submission
 if args.output.resolve().is_relative_to(args.submission.resolve()):cli.error('Evaluation output must be outside the submission.')
 if not 1<=args.timeout<=900:cli.error('Timeout must be between 1 and 900 seconds.')
 meta=tomllib.loads((ROOT/'task.toml').read_text(encoding='utf-8'))
 result={'task_id':meta['task_id'],'score':None,'passed':None,'pass_policy':'not_defined_per_specification','status':'infrastructure_error','hard_gates':[],'objective_metrics':{},'judge_results':None}
 args.output.parent.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory(prefix='eval-',dir=args.output.parent) as folder:
  report=Path(folder)/'raw.json'
  try:
   sub=args.submission.resolve()
   sealed=None
   mode=os.getenv('OMNIALE_SPRITE_REBUILD')
   if not mode or (args.playback_receipt and args.playback_key_file):
    try:
     sealed=playback_receipt.binding(sub)
    except (OSError,ValueError):
     pass  # Preserve the legacy gates for invalid submissions.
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
    if old.get('status') in ('evaluation_error','infrastructure_error') or result.get('evaluation_errors'):result.update(status='infrastructure_error',score=None,passed=None,unresolved=[])
    if result.get('status')in ('pending_content_review','needs_automatic_review'):
     if mode != 'preflight':
      try:
       if sealed is None:
        raise ValueError('External browser receipt and key required')
       if mode:
        toggle=playback_receipt.verify(sub,args.playback_receipt,args.playback_key_file,sealed)
       else:
        with playback_receipt.automatic(sub,args.playback_receipt,args.playback_key_file) as (receipt,key):
         toggle=playback_receipt.verify(sub,receipt,key,sealed)
      except (OSError,ValueError,TypeError) as exc:
       toggle=dict(value=None,evidence='Playback verification pending: '+str(exc)[:400])
      result['objective_metrics']['sprite_objective']['20-Q-toggle']=toggle
     score_review(ROOT,args.submission.resolve(),result,args.content_review,
                  os.getenv('OMNIALE_JUDGE_COMMAND'),os.getenv('OMNIALE_JUDGE_MODEL'),
                  preflight_only=args.preflight_only, awaiting_rebuild=mode=='preflight')
     if sealed and playback_receipt.binding(sub)!=sealed:
      result.update(status='infrastructure_error',score=None,passed=None,unresolved=[],
                     infrastructure_error_reason='Submission changed during evaluation')
    score=result.get('score')
    if score is not None and (type(score) not in (int,float) or not math.isfinite(score) or not 0<=score<=100):raise ValueError('Invalid score')
  except subprocess.TimeoutExpired:result.update(status='infrastructure_error',error='Evaluator timeout; do not record as a model zero.')
  except (OSError,ValueError,RuntimeError,TypeError,KeyError,subprocess.SubprocessError) as e:result.update(status='infrastructure_error',score=None,error=str(e))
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

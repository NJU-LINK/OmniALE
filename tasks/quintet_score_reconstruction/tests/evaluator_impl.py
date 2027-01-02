import sys,os,time,argparse,json,hashlib,shutil,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'environment/materials'))
from engine import evaluate,store
import judge
if __name__=='__main__':
 cli=argparse.ArgumentParser();cli.add_argument('submission',type=Path);cli.add_argument('--output',type=Path,required=True);cli.add_argument('--artifacts',type=Path);cli.add_argument('--offline',action='store_true');cli.add_argument('--review',type=Path);a=cli.parse_args();src=a.submission.resolve();out=a.output.resolve();start=time.monotonic()
 review=a.review.resolve() if a.review else None
 if review is not None and (review/'judge').is_dir(): review=(review/'judge').resolve()
 if review is not None and (review.is_relative_to(src) or out.is_relative_to(review)):
  raise ValueError('Use a separate organizer review directory')
 if sys.flags.optimize:raise ValueError('Optimized mode disables freeze checks')
 assert src.is_dir() and sys.flags.optimize==0
 d=a.artifacts.resolve() if a.artifacts else out.parent/'artifacts';assert not d.is_relative_to(src) and not d.is_relative_to(ROOT);d.mkdir(parents=True,exist_ok=False)
 os.chdir(d)
 lock=json.loads((ROOT/'tests/GT_FREEZE.json').read_text());digest=lambda f:hashlib.sha256(f.read_bytes()).hexdigest()
 for name,h in lock['files'].items():assert digest(ROOT/name)==h,name
 assert digest(ROOT.parents[1]/'evaluation'/ROOT.name/'events.json')==lock['events_sha256']
 g=evaluate(src,d,not a.offline and review is None,review)
 if review is not None:g['review_directory']=str(review)
 if g.get('evaluation_errors') or g['pending']:
  g['status'] = 'infrastructure_error'
  g['score'] = None
  g['score_100'] = None
  if g['pending'] and not g.get('evaluation_errors'):
   g['reason'] = 'Automated evidence is incomplete; no human adjudication is permitted'
 else:
   g['status'] = 'hard_gate_failed' if not g['valid'] else 'evaluated'
 g.update(task_id=ROOT.name,passed=None,pass_policy='not_defined_per_specification',judge_profile=judge.PARAMS,elapsed_seconds=round(time.monotonic()-start,4))
 store(out,g)

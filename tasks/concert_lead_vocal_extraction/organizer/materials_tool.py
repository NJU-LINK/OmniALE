"""Organizer-only material preparation and fail-closed preflight. No network in model runtime."""
from pathlib import Path
import argparse,json,hashlib,shutil,sys,subprocess,os
ROOT=Path(__file__).resolve().parents[1]
def sha(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def write(p,d):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n')
def inside(base,path):
 p=base/path
 if not p.resolve().is_relative_to(base.resolve()):raise ValueError('Unsafe relative path: '+path)
 return p

def verify(phase=1,probe=False):
 manifest=read(ROOT/'organizer/materials.lock.json');errors=[];checked=0
 if phase!=1:raise ValueError('This task has only one release phase')
 for item in manifest['files']:
  if item.get('phase',1)>phase:continue
  p=inside(ROOT,item['package_path'])
  if not p.is_file() or p.is_symlink():errors.append({'path':item['path'],'reason':'missing_or_symlink'});continue
  if not item.get('sha256'):errors.append({'path':item['path'],'reason':'version_not_registered'});continue
  if p.stat().st_size!=item['bytes'] or sha(p)!=item['sha256']:errors.append({'path':item['path'],'reason':'version_mismatch'});continue
  checked+=1
  if probe and p.suffix.lower() in ['.mp4','.mkv','.webm','.wav','.aif']:
   try:
    data=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(p)],timeout=60))
    if not data.get('streams'):raise ValueError('No playable streams')
   except (OSError,ValueError,subprocess.SubprocessError) as e:errors.append({'path':item['path'],'reason':'decode_probe_failed','error':str(e)})
 allowed={i['package_path'] for i in manifest['files']}
 for p in (ROOT/'environment/materials').rglob('*'):
  if p.is_file() and str(p.relative_to(ROOT)) not in allowed:errors.append({'path':str(p.relative_to(ROOT)),'reason':'not_in_allowlist'})
 return {'task_id':manifest['task_id'],'phase':phase,'ready':not errors,'checked_files':checked,'errors':errors,'model_time_started':False}

def prepare(source=None,mapping=None,phase=1):
 manifest=read(ROOT/'organizer/materials.lock.json');mapping=read(mapping) if mapping else {};copied=[]
 base=Path(source).resolve() if source else None
 for item in manifest['files']:
  if item.get('phase',1)>phase:continue
  dst=inside(ROOT,item['package_path'])
  if dst.is_file() and item.get('sha256') and sha(dst)==item['sha256']:continue
  candidate=mapping.get(item['path'])
  src=Path(candidate).resolve() if candidate else inside(base,item['path']) if base else None
  if src is None or not src.is_file():continue
  if not item.get('sha256') or sha(src)!=item['sha256']:raise ValueError('Unregistered input version: '+str(src))
  dst.parent.mkdir(parents=True,exist_ok=True);tmp=dst.with_name(dst.name+'.preparing');shutil.copy2(src,tmp);tmp.replace(dst);copied.append(item['path'])
 result=verify(phase);result['imported_files']=copied;return result

def export_runtime(destination,phase=1):
 result=verify(phase)
 if not result['ready']:return result
 dest=Path(destination).resolve()
 if dest==ROOT or dest.is_relative_to(ROOT):raise ValueError('Runtime destination must be outside task package')
 dest.mkdir(parents=True,exist_ok=True)
 if any(dest.iterdir()):raise ValueError('Runtime destination must be empty')
 m=read(ROOT/'organizer/materials.lock.json')
 for item in m['files']:
  if item.get('phase',1)>phase:continue
  q=inside(dest/'materials',item['path']);q.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/item['package_path'],q)
 instruction=ROOT/('stage2_release/instruction.md' if phase==2 else 'instruction.md');shutil.copy2(instruction,dest/'instruction.md')
 env=ROOT/'environment/ENVIRONMENT.md'
 if env.exists():shutil.copy2(env,dest/'ENVIRONMENT.md')
 for n in ['work','output']:(dest/n).mkdir()
 if (dest/'materials/starter').is_dir():shutil.copytree(dest/'materials/starter',dest/'output',dirs_exist_ok=True)
 return {**result,'runtime_directory':str(dest),'private_directories_exported':False}

def main():
 p=argparse.ArgumentParser();sub=p.add_subparsers(dest='command',required=True)
 for name in ['verify','prepare','export-runtime']:
  s=sub.add_parser(name);s.add_argument('--phase',type=int,choices=[1],default=1);s.add_argument('--report',type=Path)
  if name=='verify':s.add_argument('--probe',action='store_true')
  elif name=='prepare':s.add_argument('--from-directory',type=Path);s.add_argument('--mapping',type=Path)
  else:s.add_argument('destination',type=Path)
 a=p.parse_args()
 try:
  if a.command=='verify':r=verify(a.phase,a.probe)
  elif a.command=='prepare':r=prepare(a.from_directory,a.mapping,a.phase)
  else:r=export_runtime(a.destination,a.phase)
 except (ValueError,OSError) as e:r={'ready':False,'error':str(e),'model_time_started':False}
 if a.report:write(a.report,r)
 print(json.dumps(r,ensure_ascii=False,indent=2));return 0 if r['ready'] else 2
if __name__=='__main__':sys.exit(main())

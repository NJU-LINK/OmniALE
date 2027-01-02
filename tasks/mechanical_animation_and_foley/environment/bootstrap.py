from pathlib import Path
import argparse,shutil
p=argparse.ArgumentParser();p.add_argument('--materials',type=Path,default=Path('/workspace/materials'));p.add_argument('--output',type=Path,default=Path('/workspace/output'));a=p.parse_args()
a.output.mkdir(parents=True,exist_ok=True)
if any(f.name!='node_modules' for f in a.output.iterdir()):raise SystemExit('Output must be empty apart from the organizer dependency mount.')
shutil.copytree(a.materials/'starter',a.output,dirs_exist_ok=True)
print('Starter initialized. Mount the shared node_modules read-only before starting the candidate.')

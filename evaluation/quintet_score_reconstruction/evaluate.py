from pathlib import Path
import subprocess,sys
p=Path(__file__).resolve().parent
raise SystemExit(subprocess.call([sys.executable,str(p.parents[1]/'tasks'/p.name/'tests/evaluator.py'),*sys.argv[1:]]))

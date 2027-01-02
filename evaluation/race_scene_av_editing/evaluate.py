from pathlib import Path
import subprocess
import sys

evaluation_dir = Path(__file__).resolve().parent
task = evaluation_dir.parents[1] / "tasks" / evaluation_dir.name
raise SystemExit(subprocess.call([sys.executable, str(task / "tests" / "evaluator.py"), *sys.argv[1:]]))

"""Load the repository's shared verifier from a task package."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'evaluation'))
from task_package_verifier import main

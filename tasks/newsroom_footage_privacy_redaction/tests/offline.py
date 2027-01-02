"""Compatible host entry for grading precomputed Payload replays."""
from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).with_name("evaluator.py")), run_name="__main__")

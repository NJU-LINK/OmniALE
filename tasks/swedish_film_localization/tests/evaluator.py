"""Run the task's automatic scoring on the evaluator host."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("submission", nargs="?", type=Path)
    parser.add_argument("--submission", dest="named_submission", type=Path)
    parser.add_argument("--output", "--report", type=Path, default=Path("eval_result.json"))
    args = parser.parse_args()
    if (args.submission is None) == (args.named_submission is None):
        parser.error("Supply one submission directory")
    submission = (args.submission or args.named_submission).resolve()
    output = args.output.resolve()
    if output.is_relative_to(submission):
        parser.error("Evaluation output must be outside the submitted files")
    if output == REPO or output.is_relative_to(REPO):
        parser.error("Evaluation output must be outside the benchmark repository")
    output.parent.mkdir(parents=True, exist_ok=True)
    work = output.parent / (output.stem + ".auto-work")
    if work.resolve().is_relative_to(submission) or work.is_symlink():
        parser.error("Evaluation work directory must be outside the submitted files")
    # Preserve the caller's report path and keep per-answer automated evidence beside it.
    proc = subprocess.run([
        sys.executable, str(REPO / "evaluation/batch_lab_judge.py"), "--repo", str(REPO),
        "--task", ROOT.name, "--submission", str(submission), "--output", str(work), "--evaluate",
    ], check=False)
    generated = work / "eval_result.json"
    if proc.returncode == 0 and generated.is_file():
        with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as stream:
            temporary = Path(stream.name)
        try:
            shutil.copyfile(generated, temporary)
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
        return 0
    return proc.returncode or 1


if __name__ == "__main__":
    raise SystemExit(main())

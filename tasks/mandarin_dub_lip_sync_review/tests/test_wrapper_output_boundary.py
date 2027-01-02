"""Exercise the automatic task CLI with a synthetic host adapter."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = """import json, sys
from pathlib import Path
def value(flag):
    return sys.argv[sys.argv.index(flag)+1]
report = Path(value('--output')) / 'eval_result.json'
report.parent.mkdir(parents=True, exist_ok=True)
report.write_text(json.dumps({'status': 'completed', 'score': 73,
                              'submission': value('--submission')}))
"""


class AutomaticWrapperTests(unittest.TestCase):
    def test_cli_and_removed_options(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            repo = base / "repo"
            tests = repo / "tasks" / ROOT.name / "tests"
            tests.mkdir(parents=True)
            adapter = repo / "evaluation" / "batch_lab_judge.py"
            adapter.parent.mkdir()
            adapter.write_text(ADAPTER, encoding="utf-8")
            wrapper = tests / "evaluator.py"
            shutil.copyfile(ROOT / "tests/evaluator.py", wrapper)
            submission = base / "candidate"
            submission.mkdir()
            output = base / "score.json"

            def invoke(*args):
                return subprocess.run([sys.executable, str(wrapper), *map(str,args)],
                                      cwd=base, capture_output=True, text=True, timeout=12)

            for args in ([submission, "--output", output],
                         ["--report", output, "--submission", submission]):
                result = invoke(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(output.read_bytes()),
                                 {"status": "completed", "score": 73, "submission": str(submission)})
                output.unlink()

            inside = submission / "eval_result.json"
            self.assertEqual(invoke("--output", inside, submission).returncode, 2)
            for flag in ("--review", "--evidence-review", "--certified-review"):
                result = invoke(submission, flag, base / "review.json", "--output", output)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("unrecognized arguments", result.stderr)
            self.assertFalse(output.exists())
            self.assertFalse(inside.exists())


if __name__ == "__main__":
    unittest.main()

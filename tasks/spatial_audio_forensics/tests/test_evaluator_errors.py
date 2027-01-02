"""A host failure must not be converted into a scored model zero."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class EvaluatorStatus(unittest.TestCase):
    def run_report(self, raw):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'tests').mkdir()
            (root/'submission').mkdir()
            (root/'task.toml').write_text('task_id = "status-regression"\n')
            shutil.copyfile(Path(__file__).with_name('evaluator_impl.py'), root/'tests/evaluator.py')
            script = ('import json,sys\nfrom pathlib import Path\n'
                      'data=json.loads('+repr(json.dumps(raw))+')\n'
                      'Path(sys.argv[sys.argv.index("--output")+1]).write_text(json.dumps(data))\n')
            (root/'tests/evaluator_legacy.py').write_text(script)
            subprocess.run([sys.executable,str(root/'tests/evaluator.py'),str(root/'submission'),
                            '--output',str(root/'result.json')],check=True,capture_output=True)
            return json.loads((root/'result.json').read_text())

    def test_infrastructure_error_with_failed_gate_has_no_score(self):
        result = self.run_report(dict(status='hard_gate_failed', score=0.,
              hard_checks=[dict(id='format',passed=False)], evaluation_errors=['Docker authorization denied']))
        self.assertEqual(result['status'], 'infrastructure_error')
        self.assertIsNone(result['score'])
        self.assertEqual(result['candidate_gate_failures'][0]['id'], 'format')

    def test_real_candidate_failure_still_scores_zero(self):
        result = self.run_report(dict(status='hard_gate_failed',hard_checks=[dict(id='missing',passed=False)],evaluation_errors=[]))
        self.assertEqual(result['status'], 'hard_gate_failed')
        self.assertEqual(result['score'], 0.)

    def test_plain_evaluation_error_has_no_score(self):
        result = self.run_report(dict(status='evaluation_error',score=0.,hard_checks=[],evaluation_errors=['Host failure']))
        self.assertEqual(result['status'], 'infrastructure_error')
        self.assertIsNone(result['score'])


if __name__ == '__main__':
    unittest.main()

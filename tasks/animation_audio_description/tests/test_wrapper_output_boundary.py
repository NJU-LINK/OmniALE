"""Boundary regressions use a fake evaluator; no task scores or media runs."""
from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VALUE_OPTIONS = ("--content-review", "--certified-review", "--evidence-review",
                 "--review", "--replay-receipt", "--judgments", "--stage1",
                 "--stage1-seal")
STUB = """
import argparse,json
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('submission',nargs='?')
p.add_argument('--submission',dest='named_submission')
p.add_argument('--output','--report',type=Path,required=True)
p.add_argument('--historical-regrade',action='store_true')
for flag in ('--content-review','--certified-review','--evidence-review','--review',
             '--replay-receipt','--judgments','--stage1','--stage1-seal'):
    p.add_argument(flag)
a=p.parse_args()
assert a.submission or a.named_submission
a.output.write_text(json.dumps({'status':'pending_content_review','score':None,
    'task_id':'UNIT_TEST_ONLY','observed_submission':a.named_submission or a.submission,
    'historical_regrade':a.historical_regrade}))
"""

class WrapperPathTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name)
        self.task=self.base/'task';self.tests=self.task/'tests';self.tests.mkdir(parents=True)
        self.sub=self.base/'submission';self.sub.mkdir()
        self.output=self.base/'host.json'
        shutil.copyfile(ROOT/'tests/evaluator.py',self.tests/'evaluator.py')
        (self.tests/'host_preflight.py').write_text('def check_environment(*args,**kwargs): pass\n')
        (self.tests/'evaluator_impl.py').write_text(STUB)
    def tearDown(self):self.temp.cleanup()
    def invoke(self,args,cwd=None):
        return subprocess.run([sys.executable,str(self.tests/'evaluator.py'),*map(str,args)],
                              cwd=cwd or self.base,capture_output=True,text=True,timeout=10)
    def rejected(self,args,path,cwd=None):
        run=self.invoke(args,cwd)
        self.assertEqual(run.returncode,2,run.stdout+run.stderr)
        self.assertIn('outside the submitted files',run.stderr)
        self.assertFalse(path.exists())
    def accepted(self,args):
        run=self.invoke(args)
        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        result=json.loads(self.output.read_text())
        self.assertEqual(result['status'],'pending_content_review',result)
        self.assertIsNone(result['score'])
        self.assertEqual(result['observed_submission'],str(self.sub))
        self.output.unlink()
    def test_positional_before_and_after_options(self):
        inside=self.sub/'score.json'
        for args in ([self.sub,'--output',inside],
                     ['--timeout','5',self.sub,'--output',inside],
                     ['--output',inside,'--timeout=5',self.sub],
                     ['--output='+str(inside),self.sub]):
            with self.subTest(args=args):self.rejected(args,inside)
    def test_named_and_equals_forms(self):
        inside=self.sub/'score.json'
        for args in (['--submission',self.sub,'--report',inside],
                     ['--output='+str(inside),'--submission='+str(self.sub)],
                     ['--submission='+str(self.sub),'--report='+str(inside)]):
            with self.subTest(args=args):self.rejected(args,inside)
    def test_review_values_do_not_hide_submission(self):
        inside=self.sub/'score.json'
        for option in VALUE_OPTIONS:
            for prefix in ([option,str(self.base/'review.json')],
                           [option+'='+str(self.base/'review.json')]):
                with self.subTest(option=prefix):
                    self.rejected([*prefix,'--timeout','5',self.sub,'--output',inside],inside)
    def test_historical_flag_and_double_dash(self):
        inside=self.sub/'score.json'
        self.rejected(['--historical-regrade','--output',inside,self.sub],inside)
        self.rejected(['--output',inside,'--',self.sub],inside)
        self.accepted(['--output',self.output,'--',self.sub])
    def test_default_output_cannot_write_into_submission(self):
        self.rejected(['--timeout','5',self.sub],self.sub/'eval_result.json',cwd=self.sub)
    def test_resolved_symlink_destination_rejected(self):
        link=self.base/'alias'
        try:
            link.symlink_to(self.sub,target_is_directory=True)
        except OSError as exc:
            if getattr(exc, 'winerror', None) != 1314:
                raise
            self.skipTest('Windows host does not permit creating symbolic links')
        self.rejected(['--timeout=5',self.sub,'--output',link/'score.json'],self.sub/'score.json')
    def test_external_report_preserves_cli_and_pending_status(self):
        self.accepted(['--timeout=5','--output='+str(self.output),self.sub])
        self.accepted(['--submission='+str(self.sub),'--report='+str(self.output)])
        for option in VALUE_OPTIONS:
            self.accepted([option,str(self.base/'review.json'),self.sub,'--output',self.output])
        self.accepted(['--historical-regrade',self.sub,'--output',self.output])
    def test_equal_submission_and_missing_submission_rejected(self):
        run=self.invoke(['--timeout','5',self.sub,'--output',self.sub])
        self.assertEqual(run.returncode,2)
        self.assertTrue(self.sub.is_dir())
        run=self.invoke(['--output',self.output])
        self.assertEqual(run.returncode,2)
        self.assertFalse(self.output.exists())
    def test_ambiguous_submission_rejected(self):
        run=self.invoke([self.sub,'--submission',self.base/'other','--output',self.output])
        self.assertEqual(run.returncode,2)
        self.assertFalse(self.output.exists())

    def test_unknown_option_cannot_mask_candidate(self):
        inside=self.sub/'score.json'
        run=self.invoke(['--new-option',self.base/'not-candidate',self.sub,'--report',inside])
        self.assertEqual(run.returncode,2,run.stdout+run.stderr)
        self.assertFalse(inside.exists())
        self.assertIn('unrecognized arguments',run.stderr)
    def test_abbreviated_flags_rejected_without_write(self):
        for flag in ('--out','--rep','--subm'):
            with self.subTest(flag=flag):
                run=self.invoke([self.sub,flag,self.output])
                self.assertEqual(run.returncode,2)
                self.assertFalse(self.output.exists())
        run=self.invoke(['--',self.sub,'--report',self.output])
        self.assertEqual(run.returncode,2)
        self.assertFalse(self.output.exists())
    def test_nonfinite_nested_metrics_return_structured_error(self):
        stub=STUB[:STUB.index('a.output.write_text')]
        stub+="a.output.write_text(json.dumps({'status':'pending_content_review','score':None,'objective_metrics':{'snr':float('nan')}}))\n"
        (self.tests/'evaluator_impl.py').write_text(stub)
        run=self.invoke([self.sub,'--output',self.output])
        self.assertEqual(run.returncode,0,run.stderr)
        report=json.loads(self.output.read_text())
        self.assertEqual(report['status'],'infrastructure_error')
        self.assertIsNone(report['score'])
        self.assertNotIn('objective_metrics',report)
    @unittest.skipUnless(sys.platform.startswith('linux'),'Linux descendant cleanup')
    def test_detached_grandchild_is_killed_at_timeout(self):
        import time
        sentinel=self.base/'orphan'
        child="import time;from pathlib import Path;time.sleep(2);Path("+repr(str(sentinel))+").write_text('orphan')"
        stub="import subprocess,sys,time\nsubprocess.Popen([sys.executable,'-c',"+repr(child)+"],start_new_session=True)\ntime.sleep(10)\n"
        (self.tests/'evaluator_impl.py').write_text(stub)
        started=time.monotonic()
        run=self.invoke([self.sub,'--output',self.output,'--timeout','1'])
        elapsed=time.monotonic()-started
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertLess(elapsed,1.9)
        report=json.loads(self.output.read_text())
        self.assertEqual(report['status'],'infrastructure_error')
        self.assertIsNone(report['score'])
        time.sleep(max(0,2.2-elapsed))
        self.assertFalse(sentinel.exists())


if __name__=='__main__':unittest.main()

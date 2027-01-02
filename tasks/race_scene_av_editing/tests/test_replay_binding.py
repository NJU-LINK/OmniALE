"""Replay contract regressions. Synthetic receipts are never calibration task scores."""
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"tests"))
from replay_binding import REPLAY_POLICY,project_binding,receipt_matches,sha256_file

class ReplayBindingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name)
        self.sub=self.base/"submission";self.sub.mkdir()
        for name in ("final.mp4","render.sh","README.md"):
            (self.sub/name).write_text("UNIT TEST ONLY "+name)
        (self.sub/"assets").mkdir()
        (self.sub/"assets/声.wav").write_bytes(b"fixture")
        self.receipt=dict(project_binding(self.sub),submission_sha256=sha256_file(self.sub/"final.mp4"),
                          status="completed",binding_ok=True,source_mounted=False,network=False,
                          schema_version=3,replay_policy=REPLAY_POLICY)
    def tearDown(self):self.temp.cleanup()
    def test_stable_and_any_file_mutation_invalidates(self):
        self.assertTrue(receipt_matches(self.receipt,self.sub))
        for name in ("render.sh","README.md","assets/声.wav","final.mp4"):
            path=self.sub/name;data=path.read_bytes();path.write_bytes(data+b" changed")
            self.assertFalse(receipt_matches(self.receipt,self.sub),name)
            path.write_bytes(data)
    def test_empty_directory_and_executable_bit_bind(self):
        (self.sub/"empty").mkdir()
        self.assertFalse(receipt_matches(self.receipt,self.sub))
        (self.sub/"empty").rmdir()
        (self.sub/"render.sh").chmod(0o755)
        self.assertFalse(receipt_matches(self.receipt,self.sub))
    def test_symlink_rejected(self):
        (self.sub/"link").symlink_to("README.md")
        with self.assertRaisesRegex(ValueError,"Symlinks"):project_binding(self.sub)
    def test_host_signal_exit_is_not_candidate_failure(self):
        fn=runpy.run_path(str(ROOT/"organizer/isolated_replay.py"))["replay_exit_is_infrastructure"]
        for code in (-9,-15,137,143):
            self.assertTrue(fn(code,"bwrap"))
            self.assertTrue(fn(code,"docker"))
        self.assertTrue(fn(125,"docker"))
        self.assertFalse(fn(1,"bwrap"))
        self.assertFalse(fn(0,"docker"))
    def test_legacy_receipt_rejected(self):
        self.assertFalse(receipt_matches({"submission_sha256":self.receipt["submission_sha256"]},self.sub))
    def invoke(self,receipt=None,error=None,automatic=False):
        ns=runpy.run_path(str(ROOT/"tests/evaluator_impl.py"))
        fn=ns["main"]
        media=dict(duration=3,width=320,height=180,fps='24000/1001')
        read_real=ns['read']
        counts=read_real(ROOT/'tests/rubric.yaml')['layers']['L2']['items']
        items=[dict(id=f'{g}-{i:02d}',group=g,critical=False) for g,n in counts.items() for i in range(1,n+1)]
        prompts=dict(model='gemini-helium',temperature=0,items=items)
        def read_fixture(path):
            if path.name=='source_media.json':return media
            if path.name=='checklist.json':return prompts
            if path.name=='replay.json' and automatic:
                return dict(self.receipt,backend='docker',formal_docker_validation=True)
            return read_real(path)
        def machine(task,out,check,work):
            assert check==prompts
            return dict(model=check['model'],temperature=0,thinkingLevel='HIGH',votes=1,actual_votes=1,
                        submission_sha256=sha256_file(out),checklist_sha256='synthetic',
                        answers={i['id']:dict(answer='yes',evidence='fixture') for i in items}),{'actual_votes':1}
        def sha(path):
            return 'synthetic' if path.name=='checklist.json' else sha256_file(path)
        info={"format":{"duration":str(media["duration"])},"streams":[
            dict(codec_type="video",codec_name="h264",width=media["width"],height=media["height"],avg_frame_rate=media["fps"],start_time=0),
            dict(codec_type="audio",codec_name="aac",sample_rate=48000,start_time=0)]}
        output=self.base/"report.json"
        argv=["evaluator","--submission",str(self.sub),"--report",str(output)]
        if receipt is not None:
            p=self.base/"receipt.json";p.write_text(json.dumps(receipt));argv+=["--replay-receipt",str(p)]
        def fake_probe(path):
            if error:raise error
            return info
        with patch.object(sys,"argv",argv),patch.dict(fn.__globals__,{"probe":fake_probe,"read":read_fixture,"machine_review":machine,"sha":sha}),patch("subprocess.run",return_value=subprocess.CompletedProcess([],0,stderr="max_volume: -1.0 dB")):
            fn()
        return json.loads(output.read_text())
    def test_automatic_all_pass(self):
        result=self.invoke(automatic=True)
        self.assertEqual((result['status'],result['score']),('completed',100))
        self.assertTrue(result['formal_eligible'])
        self.assertEqual(result['machine_evidence']['actual_votes'],1)

    def test_consumer_stale_is_infrastructure_error_not_zero(self):
        (self.sub/"render.sh").write_text("changed but same final.mp4")
        result=self.invoke(self.receipt)
        self.assertEqual((result["status"],result["score"]),("infrastructure_error",None))
    def test_consumer_exact_tree_requires_automated_semantics(self):
        result=self.invoke(self.receipt)
        self.assertEqual((result["status"],result["score"]),("infrastructure_error",None))
    def test_legacy_mismatch_is_infrastructure_error(self):
        old = {k:v for k,v in self.receipt.items() if k != "replay_policy"}
        old.update(schema_version=2,binding_ok=False,video_proxy_rmse=1.01)
        result=self.invoke(old)
        self.assertEqual((result["status"],result["score"]),("infrastructure_error",None))

    def test_legacy_success_without_judgment_is_infrastructure_error(self):
        old = {k:v for k,v in self.receipt.items() if k != "replay_policy"}
        old["schema_version"]=2
        result=self.invoke(old)
        self.assertEqual((result["status"],result["score"]),("infrastructure_error",None))

    def test_consumer_real_replay_failure_keeps_zero(self):
        result=self.invoke({**self.receipt,"binding_ok":False})
        self.assertEqual((result["status"],result["score"]),("hard_gate_failed",0))
    def test_consumer_host_failure_and_timeout_not_zero(self):
        for error in (FileNotFoundError("missing ffprobe"),PermissionError("tool inaccessible"),subprocess.TimeoutExpired("ffprobe",90)):
            with self.subTest(error=type(error).__name__):
                result=self.invoke(error=error)
                self.assertEqual((result["status"],result["score"]),("infrastructure_error",None))
    def test_consumer_failed_producer_not_zero(self):
        result=self.invoke({**self.receipt,"status":"infrastructure_error","binding_ok":None,"error":"runtime missing"})
        self.assertEqual((result["status"],result["score"]),("infrastructure_error",None))

if __name__=="__main__":unittest.main()

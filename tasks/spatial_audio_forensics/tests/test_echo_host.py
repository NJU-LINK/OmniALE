import json
import os
import subprocess
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from echo_host import (
    BROWSER_IDS,
    PROCESS_ID,
    REQUIRED_IDS,
    _ensure_text_rendering,
    _external_urls,
    bindings,
    measure,
    _browser_measurement,
)


class EchoHostInterfaceTests(unittest.TestCase):
    def test_font_failure_is_not_a_submission_penalty(self):
        page = Mock()
        page.evaluate.side_effect = [False, False]
        with self.assertRaisesRegex(RuntimeError, 'cannot render text'):
            _ensure_text_rendering(page)
        page.evaluate.side_effect = [False, True]
        _ensure_text_rendering(page)

    def test_required_measurement_ids_are_exact(self):
        self.assertEqual(set(BROWSER_IDS + (PROCESS_ID,)), REQUIRED_IDS)
        self.assertEqual(len(REQUIRED_IDS), 5)

    def test_external_runtime_links_are_detected(self):
        with tempfile.TemporaryDirectory() as directory:
            report = Path(directory) / "report.html"
            report.write_text(
                '<a href="evidence/clip.mp4#t=0,1">local</a>'
                '<script src="https://example.invalid/app.js"></script>',
                encoding="utf-8",
            )
            self.assertEqual(_external_urls(report), ["https://example.invalid/app.js"])

    @unittest.skipUnless(os.getenv('OMNIALE_ECHO_TEST_BROWSER')=='1', 'requires sandboxed H.264 Chromium')
    def test_distinct_anchor_linked_playback_and_visible_content(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp).resolve()
            model = Path(__file__).resolve().parents[1]/'environment/materials/render_report.py'
            row = dict(record_id='C01', report_anchor='answer1', source_id='camera',
                       observation='event', source_association='camera', limitations='none',
                       evidence_focus=[dict(start_s=1.,end_s=1.5,evidence_id='E1')])
            doc = dict(findings=[row])
            manifest = dict(evidence=[dict(evidence_id='E1',preview_path='clip.mp4',path='original.wav',start_s=0)])
            (folder/'findings.json').write_text(json.dumps(doc))
            (folder/'evidence_manifest.json').write_text(json.dumps(manifest))
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=blue:s=96x64:r=24:d=3',
                            '-c:v','libx264','-pix_fmt','yuv420p',str(folder/'clip.mp4')],check=True)
            runpy.run_path(str(model))['render'](folder)
            report = folder/'report.html'
            def inspect():
                return _browser_measurement(folder,folder,dict(records=[row]),doc,report)
            good = inspect()
            self.assertTrue(all(r['value'] for r in good.values()), good)
            report.write_text(report.read_text(encoding='utf8').replace('event', 'wrong', 1)
                              .replace('href="clip.mp4#', 'href="missing.mp4#'), encoding='utf8')
            bad = inspect()
            self.assertFalse(bad[BROWSER_IDS[2]]['value'],bad)
            self.assertFalse(bad[BROWSER_IDS[3]]['value'],bad)

    def test_measure_writes_bound_host_record(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            task = root / "task"
            checklist = task / "tests" / "judge_prompts"
            checklist.mkdir(parents=True)
            (checklist / "checklist.json").write_text("{}", encoding="utf-8")
            submission = root / "submission"
            submission.mkdir()
            (submission / "findings.json").write_text("{}", encoding="utf-8")
            work = root / "work"
            report = submission / "report.html"
            coverage = {"records": [{"record_id": "C01"}]}
            document = {"findings": [{"record_id": "C01"}]}
            validation = {"valid": True}
            observations = {
                key: {"value": True, "evidence": "fixture"}
                for key in REQUIRED_IDS
            }
            with patch("echo_host._static_delivery",
                       return_value=(coverage, document, validation, report)), \
                 patch("echo_host._browser_measurement",
                       return_value=observations):
                record = measure(task, submission, work)
            self.assertEqual(record["status"], "completed")
            self.assertEqual(set(record["observations"]), REQUIRED_IDS)
            self.assertEqual(
                json.loads((work / "echo_host_record.json").read_text())["bindings"],
                bindings(task, submission, checklist / "checklist.json"),
            )


if __name__ == "__main__":
    unittest.main()

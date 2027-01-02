"""Offline integration tests. Only generated signals, labels and transport responses."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


TASK = Path(__file__).resolve().parents[1]
ENGINE = TASK.parents[1] / "evaluation"


def write(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


# Installed only on the temporary copy of the shared transport. The real client
# still serializes the request and persists its own response, answer and meta.
OFFLINE = r'''
import io

def _load_cfg(**kwargs):
    if Path("no-config").exists():
        raise RuntimeError("offline")
    return dict(model=DEFAULT_MODEL, endpoint="https://offline.invalid/", api_key="fixture")

class Offline:
    def open(self, req, timeout):
        with Path("calls").open("a") as handle:
            handle.write("request\n")
        Path("payload").write_bytes(req.data)
        if Path("unavailable").exists():
            raise RuntimeError("provider details should not leak")
        if Path("mutate").exists():
            with Path("submission/report.md").open("a") as report:
                report.write("\n")
        return io.BytesIO(Path("response").read_bytes())

urllib.request.build_opener = lambda *args: Offline()
'''


class VariantTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="lip-test-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.task = self.root / "tasks" / TASK.name
        self.sub = self.root / "submission"
        self.sub.mkdir()
        self.output = self.root / "result.json"
        tests = self.task / "tests"
        for name in ("evaluator.py", "evaluator_impl.py", "evaluator_legacy.py", "binary_review.py",
                     "evidence_contract.py", "host_preflight.py", "required_host_assets.json",
                     "sections.py", "rubric.yaml", "legacy_rubric.json", "judge_prompts/protocol.md"):
            (tests / name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(TASK / "tests" / name, tests / name)
        engine = self.root / "evaluation"
        (engine / "common").mkdir(parents=True)
        shutil.copyfile(ENGINE / "lipreading_variant_auto.py", engine / "lipreading_variant_auto.py")
        client = "common/gemini_judge_client.py"
        (engine / client).write_text((ENGINE / client).read_text() + "\n" + OFFLINE)
        mat = self.task / "environment/materials"
        self.media = mat / "input/dubbed_review.mp4"
        self.media.parent.mkdir(parents=True)
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "color=size=64x64:rate=30:duration=10", "-f", "lavfi", "-i",
                        "sine=frequency=440:sample_rate=16000:duration=10", "-threads", "1",
                        "-c:v", "libx264", "-c:a", "aac", str(self.media)], check=True)
        schema = "environment/materials/submission.schema.json"
        shutil.copyfile(TASK / schema, self.task / schema)
        public, truth, answers, items, mapping, report = [], [], [], [], {}, []
        for n in range(10):
            q = f"Q{n + 1:02}"
            public.append(dict(id=q, first_frame=n * 30, end_frame_exclusive=(n + 1) * 30,
                               start_s=n, end_s=n + 1))
            report.append(f"## {q}\n离线测试片段{n}。")
            evidence = dict(visual_frames=[n * 30, n * 30 + 6], audio_seconds=[n, n + .2],
                            visual_observation="帧序列", audio_observation="声音")
            change = dict(visual_gloss="甲的同义语", heard_gloss="乙的同义语",
                          meaning_change="不同", evidence=evidence)
            ref = dict(error_id="fixture", visual_gloss="甲", heard_gloss="乙",
                       visual_window_s=[0, 1], audio_window_s=[.5, .8])
            verdict = "mismatch" if n == 0 else "match"
            answers.append(dict(id=q, verdict=verdict, visual_gloss="示例", heard_gloss="示例",
                                evidence=evidence, changes=[] if n else [change]))
            truth.append(dict(id=q, verdict=verdict, errors=[] if n else [ref]))
            mapping[q] = [] if n else [dict(change_index=0, error_id="fixture", evidence="同义")]
            for field in ("visual", "audio", "discrepancy"):
                items.append(dict(id=q + "-" + field, segment_id=q, question="fixture"))
        write(mat / "segments.json", dict(segments=public, source_duration_s=10, frame_rate=30,
                                         source_frame_count=300))
        write(self.task / "organizer/materials.lock.json",
              dict(files=[dict(package_path=str(p.relative_to(self.task)), sha256=digest(p))
                          for p in (mat / "segments.json", self.task / schema, self.media)]))
        self.key_path = tests / "ground_truth/comparison_key.json"
        self.key = dict(status="independently_verified", media_sha256=digest(self.media), segments=truth)
        write(self.key_path, self.key)
        self.checklist = tests / "judge_prompts/checklist.json"
        write(self.checklist, dict(version="atomic-single-v2", votes=1, items=items, temperature=0,
                                   judge_model="gemini-helium", thinking="HIGH", max_concurrency=3))
        write(self.task / "SYNC_VERSION.json",
              dict(host_checklist_size=30, host_checklist_sha256=digest(self.checklist)))
        self.answers = {"segments": answers}
        write(self.sub / "answers.json", self.answers)
        (self.sub / "report.md").write_text("\n".join(report))
        self.obs = {item["id"]: dict(value=True, evidence="合成帧与音频区间") for item in items}
        self.answer = dict(binary_observations=self.obs, semantic_matches=mapping)
        self.response()

    def response(self, text=None, reason="STOP"):
        write(self.root / "response",
              dict(modelVersion="gemini-helium",
                   candidates=[dict(finishReason=reason,
                                    content=dict(parts=[dict(text=text or json.dumps(self.answer))]))]))

    def evaluate(self, *args):
        # Whitelist runtime paths. The temporary client has no credential or network access.
        env = dict(PATH=os.environ["PATH"], TMPDIR=str(self.root), PYTHONDONTWRITEBYTECODE="1")
        process = subprocess.run([sys.executable, "-B", str(self.task / "tests/evaluator.py"),
                                  "--submission", str(self.sub), "--report", str(self.output), *args],
                                 cwd=self.root, env=env, timeout=30, capture_output=True, text=True)
        self.assertEqual(process.returncode, 0, process.stderr)
        result = json.loads(self.output.read_bytes())
        self.assertIsNone(result["passed"])
        return result

    def infra(self, *args):
        result = self.evaluate(*args)
        self.assertEqual(result["status"], "infrastructure_error", result)
        self.assertIsNone(result["score"])
        return result

    def calls(self):
        path = self.root / "calls"
        return len(path.read_text().splitlines()) if path.exists() else 0

    def test_single_pass_media_and_bound_replay(self):
        import base64
        result = self.evaluate()
        self.assertEqual(result["status"], "signed_reference_check", result)
        # One visual IoU exactly 0.20, one audio miss, paraphrase accepted.
        self.assertEqual(result["score"], 99.5)
        receipt = Path(result["review_receipt"]["path"])
        record = json.loads(receipt.read_bytes())
        self.assertEqual(len(record["binary_observations"]), 30)
        self.assertEqual(len(record["semantic_matches"]), 10)
        self.assertEqual(record["actual_votes"], 1)
        self.assertEqual(record["request_sha256"], digest(self.root / "payload"))
        request = json.loads((self.root / "payload").read_bytes())
        self.assertEqual(request["generationConfig"]["temperature"], 0)
        self.assertEqual(request["generationConfig"]["thinkingConfig"]["thinkingLevel"], "HIGH")
        parts = request["contents"][0]["parts"]
        self.assertEqual(parts[2]["videoMetadata"]["fps"], 30)
        self.assertIn("离线测试片段9", parts[-2]["text"])
        for part, kind in [(parts[2], "video"), (parts[4], "audio")]:
            media = self.root / kind
            media.write_bytes(base64.b64decode(part["inlineData"]["data"]))
            actual = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                              "stream=codec_type", "-of", "csv=p=0", str(media)])
            self.assertEqual(actual.decode().strip(), kind)
        self.assertTrue(self.evaluate()["review_receipt"]["reused"])
        self.assertEqual(self.evaluate("--evidence-review", str(receipt))["score"], 99.5)
        copy = self.sub / "review.json"
        shutil.copyfile(receipt, copy)
        self.infra("--evidence-review", str(copy))
        record["votes"] = True
        write(receipt, record)
        self.infra()
        self.assertEqual(self.calls(), 1)

    def test_nonmatching_and_false_positive(self):
        self.answer["semantic_matches"]["Q01"] = []
        self.obs["Q02-audio"]["value"] = False
        self.response()
        self.answers["segments"][1]["verdict"] = "uncertain"
        write(self.sub / "answers.json", self.answers)
        result = self.evaluate()
        self.assertEqual(result["counts"]["clean_false_positives"], 1)
        self.assertEqual(result["confirmed_evidence_points"]["discrepancy"], 4)
        self.assertEqual(result["score"], 86.25)
        self.assertEqual(self.calls(), 1)

    def test_valid_zero(self):
        for row in self.answers["segments"]:
            row.update(verdict="uncertain", changes=[])
        write(self.sub / "answers.json", self.answers)
        self.answer["semantic_matches"]["Q01"] = []
        for obs in self.obs.values():
            obs["value"] = False
        self.response()
        result = self.evaluate()
        self.assertEqual((result["status"], result["score"]), ("signed_reference_check", 0))
        self.assertEqual(self.calls(), 1)

    def test_bad_submission_not_judged(self):
        self.answers["segments"][0]["evidence"]["visual_frames"] = [0, 1]
        write(self.sub / "answers.json", self.answers)
        result = self.evaluate()
        self.assertEqual((result["status"], result["score"]), ("hard_gate_failed", 0))
        self.assertEqual(self.calls(), 0)

    def test_host_requirements(self):
        self.infra("--evidence-review", str(self.root / "response"))
        write(self.key_path, dict(self.key, status="provisional"))
        self.infra()
        write(self.key_path, dict(self.key, media_sha256="wrong"))
        self.infra()
        write(self.key_path, self.key)
        (self.root / "no-config").touch()
        self.infra()
        self.checklist.write_text("{}")
        self.infra()
        self.assertEqual(self.calls(), 0)

    def test_provider_failure_never_retried(self):
        (self.root / "unavailable").touch()
        self.assertNotIn("provider details", self.infra()["error"])
        self.infra()
        self.assertEqual(self.calls(), 1)

    def test_incomplete_or_inconsistent_observations(self):
        self.obs.pop("Q02-visual")
        self.response()
        self.infra()
        self.assertEqual(self.calls(), 1)

    def test_duplicate_semantic_match(self):
        self.answer["semantic_matches"]["Q01"] *= 2
        self.response()
        self.infra()
        self.assertEqual(self.calls(), 1)

    def test_duplicate_response_key(self):
        self.response('{"binary_observations":{},' + json.dumps(self.answer)[1:])
        self.infra()
        self.assertEqual(self.calls(), 1)

    def test_changed_submission(self):
        (self.root / "mutate").touch()
        self.infra()
        self.assertEqual(self.calls(), 1)

    def test_shared_archive_serializes_identical_submissions(self):
        from concurrent.futures import ThreadPoolExecutor

        shared = self.root / "private"
        def run(index):
            out = self.root / str(index) / "out.json"
            env = dict(PATH=os.environ["PATH"], TMPDIR=str(self.root), OMNIALE_LIPREADING_REVIEW_DIR=str(shared))
            subprocess.run([sys.executable, "-B", str(self.task / "tests/evaluator.py"),
                            str(self.sub), "--output", str(out)], check=True, cwd=self.root,
                           env=env, capture_output=True, timeout=30)
            return json.loads(out.read_bytes())["review_receipt"]["reused"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(run, range(2))), [False, True])
        self.assertEqual(self.calls(), 1)

    def test_incomplete_transport(self):
        self.response(reason="MAX_TOKENS")
        self.infra()
        self.assertEqual(self.calls(), 1)

    def test_wrong_semantic_target(self):
        self.answer["semantic_matches"]["Q01"][0]["error_id"] = "unknown"
        self.response()
        self.infra()
        self.assertEqual(self.calls(), 1)

    def test_nonboolean_and_blank_citations(self):
        self.obs["Q01-audio"]["value"] = 1
        self.response()
        self.infra()
        self.obs["Q01-audio"].update(value=False, evidence=" ")
        self.response()
        with (self.sub / "report.md").open("a") as report:
            report.write("\n新答卷\n")
        self.infra()
        self.assertEqual(self.calls(), 2)

    def test_completed_transport_can_finalize_missing_receipt(self):
        result = self.evaluate()
        receipt = Path(result["review_receipt"]["path"])
        receipt.unlink()
        recovered = self.evaluate()
        self.assertEqual(recovered["status"], "signed_reference_check", recovered)
        self.assertTrue(recovered["review_receipt"]["reused"])
        self.assertEqual(self.calls(), 1)

    def test_stale_reference_or_raw_response(self):
        receipt = Path(self.evaluate()["review_receipt"]["path"])
        write(self.key_path, dict(self.key, revision="changed"))
        self.infra()
        write(self.key_path, self.key)
        write(receipt.parent / "raw_response.json", {})
        self.infra()
        self.assertEqual(self.calls(), 1)


if __name__ == "__main__":
    unittest.main()

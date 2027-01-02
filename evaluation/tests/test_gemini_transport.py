"""Offline checks for evidence reuse and incomplete judgments."""
import importlib.util
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "transport", Path(__file__).resolve().parents[1] / "common/gemini_judge_client.py")
client = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client)


class TransportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = patch.dict(os.environ, GEMINI_ENDPOINT="https://example.invalid/gemini",
                              GEMINI_API_KEY="test", GEMINI_MODEL=client.DEFAULT_MODEL,
                              GEMINI_THINKING_LEVEL="HIGH", OMNIALE_JUDGE_BACKEND="gemini")
        self.env.start()
        self.addCleanup(self.env.stop)
        opener = patch("urllib.request.build_opener")
        self.open = opener.start().return_value.open
        self.addCleanup(opener.stop)
        self.part = {"text": '{"accepted": true}'}
        self.candidate = {"finishReason": "STOP", "content": {"parts": [self.part]}}
        self.raw = {"modelVersion": client.DEFAULT_MODEL, "candidates": [self.candidate]}

    def call(self, prompt="initial", **kw):
        self.open.return_value.__enter__.return_value.read.return_value = json.dumps(self.raw).encode()
        return client._post_gemini([{"parts": [{"text": prompt}]}], self.root, max_retries=1, **kw)

    def test_reuse_and_invalidation(self):
        self.call()
        self.call()
        self.assertEqual(self.open.call_count, 1)
        self.call("changed")
        (self.root / "answer.json").write_text("{}")
        self.assertTrue(self.call("changed")["accepted"])
        (self.root / "raw_response.json").write_text("{}")
        self.call("changed")
        self.assertEqual(self.open.call_count, 4)

    def test_bad_policy_cannot_reuse(self):
        self.call()
        for key, value in [("GEMINI_MODEL", "other"), ("OMNIALE_JUDGE_BACKEND", "other"),
                           ("GEMINI_ENDPOINT", "https://example.invalid/models/other:generateContent")]:
            with patch.dict(os.environ, {key: value}), self.assertRaises(ValueError):
                self.call()
        with self.assertRaises(ValueError):
            self.call(thinking_level="LOW")
        with self.assertRaises(ValueError):
            self.call(temperature=1)
        self.assertEqual(self.open.call_count, 1)

    def test_no_result_for_invalid_responses(self):
        for obj, key, value in [(self.raw, "modelVersion", "other"),
                                (self.candidate, "finishReason", "MAX_TOKENS"),
                                (self.part, "thought", True)]:
            with patch.dict(obj, {key: value}), self.assertRaises(RuntimeError):
                self.call()
            self.assertFalse((self.root / "meta.json").exists())

    def test_missing_model_version(self):
        self.raw.pop("modelVersion")
        with self.assertRaises(RuntimeError):
            self.call()
        self.assertFalse((self.root / "meta.json").exists())

    def test_incomplete_and_ambiguous_answers_are_never_salvaged(self):
        for text in ('{"id": true, "id": false}', '[{"ok": true}', '{"score":NaN}',
                     '{"score":1e999}', '```json\n{}\n```\n```json\n{}\n```',
                     '```json\n{"id": true}', '{"outer":{"id":true,"id":false}}'):
            with self.subTest(text=text), patch.dict(self.part, text=text), self.assertRaises(RuntimeError):
                self.call()
            self.assertFalse((self.root / 'meta.json').exists())
        with patch.dict(self.part, text='```json\n[{"ok": true}]\n```'):
            self.assertEqual(self.call(), [{"ok": True}])

    def test_ambiguous_envelope_is_not_a_vote(self):
        with patch.dict(self.raw, candidates=[self.candidate, self.candidate]), self.assertRaises(RuntimeError):
            self.call()
        raw = json.dumps(self.raw).replace('"STOP"', '"MAX_TOKENS", "finishReason":"STOP"')
        self.open.return_value.__enter__.return_value.read.return_value = raw.encode()
        with self.assertRaises(RuntimeError):
            client._post_gemini([], self.root, max_retries=1)
        self.assertFalse((self.root / 'meta.json').exists())

    def test_cache_rechecks_raw_response_and_answer_agreement(self):
        self.call()
        meta = self.root / 'meta.json'
        for key, name, value in [('raw_sha256', 'raw_response.json',
                                  dict(self.raw, candidates=[self.candidate, self.candidate])),
                                 ('answer_sha256', 'answer.json', {'accepted': 1})]:
            data = json.dumps(value).encode()
            (self.root / name).write_bytes(data)
            meta.write_text(json.dumps({**json.loads(meta.read_bytes()), key: client._sha256_bytes(data)}))
            self.assertIs(self.call()['accepted'], True)
        self.assertEqual(self.open.call_count, 3)

    def test_fallback_endpoint_cannot_override_model_policy(self):
        with patch.dict(os.environ, GEMINI_ENDPOINT='', GEMINI_API_CONFIG=str(self.root / 'absent')):
            with self.assertRaises(ValueError):
                self.call(fallback_endpoint='https://example.invalid/models/other:generateContent')
        self.open.assert_not_called()

"""Synthetic batch transport tests. Never open a network connection."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2] / 'evaluation')]
import sports_review as sr
from sports_batches import plan
from variant_judge import MODEL


@unittest.skipUnless(os.name == 'posix', 'official file locks require Linux')
class ReceiptTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.out = self.base / 'artifacts'
        self.out.mkdir()
        self.sub = self.base / 'submission'
        self.sub.mkdir()
        (self.sub / 'mock.txt').write_text('fixture')
        self.task = self.base / 'tasks/indonesia'
        self.config = dict(model=MODEL, thinking='HIGH', prompt='Fixture')
        self.media = self.base / 'minute.wav'
        self.media.write_bytes(b'synthetic')
        extras = {f'extra:{i}': dict(seconds=[2522.0]) for i in range(1, 22)}
        self.batches = plan({'batches': []}, {}, {}, extras, [('Original audio, 60s', self.media)])
        self.sent = []
        self.fail = None
        env = patch.dict(os.environ, GEMINI_MODEL=MODEL, GEMINI_API_KEY='offline-test',
                         GEMINI_ENDPOINT='https://example.invalid/models/'+MODEL+':generateContent',
                         OMNIALE_JUDGE_COMMAND='', OMNIALE_JUDGE_MODEL=MODEL, GEMINI_THINKING_LEVEL='HIGH',
                         GEMINI_AUTH_HEADER='x-goog-api-key', OMNIALE_JUDGE_BACKEND='gemini')
        env.start()
        self.addCleanup(env.stop)
        opener = patch('urllib.request.build_opener')
        opener.start().return_value.open.side_effect = self.mock_send
        self.addCleanup(opener.stop)
        old_path = sys.path[:]
        self.addCleanup(lambda: sys.path.__setitem__(slice(None), old_path))

    def mock_send(self, request, **kwargs):
        from unittest.mock import MagicMock
        body = json.loads(request.data)
        self.assertEqual(body['generationConfig']['maxOutputTokens'], 32768)
        self.assertEqual(body['generationConfig']['thinkingConfig'], {'thinkingLevel': 'HIGH'})
        parts = body['contents'][0]['parts']
        self.assertEqual(len(parts), 3)
        units = json.loads(parts[-1]['text'].splitlines()[-1])
        ids = list(units['extras'])
        self.sent.append(ids)
        response = dict(visual={}, audio={}, extras={k: dict(value=0, citation_seconds=2522,
                                                             reason='Silent') for k in ids})
        stop = 'STOP'
        if ids[0] == 'extra:11':
            if self.fail == 'truncated':
                stop = 'MAX_TOKENS'
            elif self.fail == 'omitted':
                response['extras'].pop(ids[0])
        raw = dict(modelVersion=MODEL, candidates=[dict(
            finishReason=stop, content=dict(parts=[dict(text=json.dumps(response))]))])
        context = MagicMock()
        context.__enter__.return_value.read.return_value = json.dumps(raw).encode()
        return context

    def review(self, receipt=None):
        self.result = {'judge_request': {}}
        return sr.review_batches(self.task, self.sub, self.out, self.result, self.config,
                                 dict(submission=sr.submission_files(self.sub)), self.batches,
                                 receipt, None)

    def check_recovery(self, error):
        self.fail = error
        with self.assertRaisesRegex(RuntimeError, 'extras-02'):
            self.review()
        self.assertEqual(len(self.sent), 3)
        self.assertNotIn('machine_evidence', self.result)
        self.assertNotIn('judge_receipt', self.result)
        self.assertEqual(len(list(self.out.glob('*.batch.json'))), 2)
        self.fail = None
        answer = self.review()
        self.assertEqual(len(answer['extras']), 21)
        self.assertEqual(len(self.sent), 4)
        self.assertEqual(self.sent[-1], self.sent[1])
        self.assertEqual(self.result['judge_request']['reused_batches'], 2)
        self.assertEqual(len(self.result['machine_evidence']['batches']), 3)
        receipt = Path(self.result['judge_receipt'])
        self.assertEqual(self.review(receipt), answer)
        self.assertTrue(self.result['judge_request']['reused'])
        self.assertEqual(self.review(), answer)
        self.assertEqual(len(self.sent), 4)

    def test_submission_sizes_with_missing_evidence_and_extras(self):
        # Counts only. No submission text, real reference labels or media are used.
        frozen = {'batches': [{'shots': [{'id': f'R{4*g+i}S1'} for i in range(1,5)]}
                              for g in range(6)]}
        for count, boards, extra in ((96,22,15), (112,23,28), (113,24,26)):
            visual, media = {}, []
            for i in range(1, boards + 1):
                sid = f'R{i}S1'
                media.append((sid + ': board', self.media))
                for check in sr.VISUAL:
                    visual[check+':'+sid] = dict(shot=sid, category=check, allowed_citations=['p1'])
            for i in (1, 2):
                visual[f'claim-{i}'] = dict(category='tactical_evidence', rallies=[i], allowed_citations=['p1'])
                media.append((f'Original rally R{i} at 0', self.media))
            if count in (96,113):
                visual['claim-2']['rallies'].append(3)
                media.append(('Original rally R3 at 0', self.media))
            media.append(('Original audio, 60s', self.media))
            self.assertEqual(len(media), 28 if count == 113 else 26)
            audio = {f'audio:B{i}': dict(reference=dict(seconds=[2521+i]), candidates={})
                     for i in range(13)}
            extras = {f'extra:{i}': dict(seconds=[2522]) for i in range(extra)}
            batches = plan(frozen, visual, audio, extras, media)

            def fixture(request):
                units = request['units']
                return dict(visual={k:dict(value=0,citation='p1',reason='fixture')
                                    for k in units['visual']},
                            audio={k:dict(audible=True,same_source=[],same_event=[],reason='fixture',
                                          citation_seconds=v['reference']['seconds'][0])
                                   for k,v in units['audio'].items()},
                            extras={k:dict(value=0,citation_seconds=2522,reason='fixture')
                                    for k in units['extras']})

            result = {'judge_request': {}}
            merged = sr.review_batches(self.task, self.sub, self.out, result, self.config,
                                        dict(submission=sr.submission_files(self.sub)), batches, None, fixture)
            sr.validate(merged, visual, audio, extras)
            stats = result['judge_request']['batches']
            self.assertEqual(sum(row['items'] for row in stats), count)
            self.assertEqual(len(stats), 9 + (extra + 9) // 10)
            self.assertLessEqual(max(row['items'] for row in stats), 12)
            self.assertFalse(self.sent)
            self.assertNotIn('machine_evidence', result)
            self.assertEqual(list(self.out.iterdir()), [])

    def test_max_tokens_resume(self):
        self.check_recovery('truncated')

    def test_invalid_stop_resume(self):
        self.check_recovery('omitted')

    def test_tampered_raw_cannot_be_replayed(self):
        self.review()
        path = Path(self.result['judge_receipt'])
        log = self.result['machine_evidence']['batches']['extras-03']
        (Path(log['log']) / 'raw_response.json').write_text('{}')
        with self.assertRaisesRegex(RuntimeError, 'extras-03'):
            self.review(path)
        self.assertNotIn('machine_evidence', self.result)
        self.assertEqual(len(self.sent), 3)

    def test_changed_media_or_answer_rejected_offline(self):
        self.review()
        path = Path(self.result['judge_receipt'])
        self.media.write_bytes(b'different')
        with self.assertRaises(ValueError):
            self.review(path)
        self.media.write_bytes(b'synthetic')
        obj = sr.read(path)
        obj['response']['extras']['extra:1']['value'] = 1
        obj['response_sha256'] = sr.fingerprint(obj['response'])
        sr.atomic_json(path, obj)
        with self.assertRaises(ValueError):
            self.review(path)
        self.assertEqual(len(self.sent), 3)

    def test_missing_sidecar_cannot_invoke_provider(self):
        self.review()
        path = Path(self.result['judge_receipt'])
        next(self.out.glob('*.batch.json')).unlink()
        with self.assertRaises(RuntimeError):
            self.review(path)
        self.assertEqual(len(self.sent), 3)


if __name__ == '__main__':
    unittest.main()

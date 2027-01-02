"""Exercise the real PDF renderer and client without contacting a judge."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import judge


class SingleReview(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = Path(tmp.name) / 'logs'
        self.pdf = self.dest.parent / 'player_1.pdf'
        with judge.pdf.open() as doc:
            for _ in range(2):
                doc.new_page(width=100, height=100)
            doc.save(self.pdf)
        env = patch.dict(os.environ, GEMINI_API_KEY='offline-test',
                         GEMINI_MODEL=judge.MODEL, GEMINI_THINKING_LEVEL='HIGH',
                         OMNIALE_JUDGE_BACKEND='gemini',
                         GEMINI_ENDPOINT='https://example.invalid/models/'+judge.MODEL+':generateContent')
        env.start()
        self.addCleanup(env.stop)
        opener = patch('urllib.request.build_opener')
        self.send = opener.start().return_value.open
        self.addCleanup(opener.stop)
        self.row = {key: {'v': 1} for key in judge.KEYS}

    def review(self, count=1):
        part = {'text': json.dumps(self.row)}
        candidate = {'finishReason': 'STOP', 'content': {'parts': [part]}}
        raw = {'modelVersion': judge.MODEL, 'candidates': [candidate] * count}
        self.send.return_value.__enter__.return_value.read.return_value = json.dumps(raw).encode()
        return judge.judge(self.pdf, self.dest)

    def test_all_pages_once(self):
        self.assertEqual(self.review(), self.row)
        self.send.assert_called_once()
        payload = json.loads(self.send.call_args.args[0].data)
        self.assertEqual(len(payload['contents'][0]['parts']), 3)
        self.assertEqual(payload['generationConfig']['thinkingConfig']['thinkingLevel'], 'HIGH')
        receipt = json.loads((self.dest / 'receipt.json').read_bytes())
        self.assertEqual(receipt['actual_votes'], 1)
        self.assertEqual(receipt['manifest_sha256'], judge.sha(self.dest / 'manifest.json'))

    def test_one_number_after_five_complete_reviews(self):
        players = list(range(1, 6))
        rows, receipts = {}, {}
        for player in players:
            self.pdf = self.dest.parent / f"player_{player}.pdf"
            self.dest = self.dest.parent / f"logs{player}"
            if player > 1:
                self.pdf.write_bytes((self.pdf.parent / "player_1.pdf").read_bytes())
            if player == 5:
                self.row["V01"] = dict(v=0, page=1, where="system 1", reason="overlap", box=[1,1,3,3])
            rows[player] = self.review()
            receipts[player] = judge.sha(self.dest / "receipt.json")
        self.assertEqual(self.send.call_count, 5)
        points, score = judge.final_score(88.7081872465323, players, rows, receipts)
        self.assertEqual(points, 9.8)
        self.assertAlmostEqual(score, 98.5081872465323)
        del receipts[4]
        with self.assertRaises(ValueError):
            judge.final_score(88.7081872465323, players, rows, receipts)

    def test_part_cap_and_empty_submission(self):
        self.assertEqual(judge.final_score(52, [], {}, {}), (0, 0))
        self.assertEqual(judge.final_score(52, [1], {1: self.row}, {1: "receipt"}), (2, 20))
        with self.assertRaises(ValueError):
            judge.final_score(52, [1, 1], {1: self.row}, {1: "receipt"})

    def test_incomplete_no_retry(self):
        del self.row['V01']
        with self.assertRaises((AssertionError, ValueError)):
            self.review()
        self.send.assert_called_once()
        self.assertFalse((self.dest / 'receipt.json').exists())

    def test_no_multiple_candidates(self):
        with self.assertRaises((ValueError, RuntimeError)):
            self.review(3)
        self.assertFalse((self.dest / 'receipt.json').exists())

    def test_no_old_votes(self):
        self.dest.mkdir()
        (self.dest / 'majority.json').write_text(json.dumps(self.row))
        with self.assertRaises(FileExistsError):
            self.review()
        self.send.assert_not_called()


    def test_existing_review_is_verified_without_new_call(self):
        self.assertEqual(self.review(), self.row)
        self.assertEqual(judge.verify_review(self.pdf, self.dest), self.row)
        self.send.assert_called_once()

    def test_tampered_receipt_is_rejected(self):
        self.review()
        receipt = json.loads((self.dest / 'receipt.json').read_bytes())
        receipt['result']['V01'] = {'v': 0, 'page': 1, 'where': 'system 1',
                                    'reason': 'fixture obstruction', 'box': [1, 1, 2, 2]}
        (self.dest / 'receipt.json').write_text(json.dumps(receipt))
        with self.assertRaises(ValueError):
            judge.verify_review(self.pdf, self.dest)
        self.send.assert_called_once()


if __name__ == '__main__':
    unittest.main()

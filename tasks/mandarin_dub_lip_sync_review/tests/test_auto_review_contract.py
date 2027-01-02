import unittest

from evaluator_legacy import reduce_auto_review


class AutomaticReviewContractTests(unittest.TestCase):
    def test_missing_or_partial_receipt_stays_unscored(self):
        self.assertEqual(reduce_auto_review(None), {})
        self.assertEqual(reduce_auto_review({}), {})
        self.assertEqual(
            reduce_auto_review({"binary_observations": {}}),
            {},
        )

    def test_review_rows_are_not_invented_for_missing_segments(self):
        partial = {
            "binary_observations": {
                "02-Q01-visual": {"value": True, "evidence": "fixture"}
            },
            "semantic_matches": {},
        }
        self.assertEqual(reduce_auto_review(partial), {})


if __name__ == "__main__":
    unittest.main()

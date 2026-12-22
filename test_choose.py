"""Acceptance checks for Exercise 1. The gap checks fail until choose() has its first rule."""

import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from agent import choose, investigate
from lab import get_case

MANUAL = {"answer": "manual"}


class FirstRuleTests(unittest.TestCase):
    def setUp(self):
        # Stand in for the keyboard, so a call to ask() means "left to the person".
        patcher = patch("agent.ask", return_value=MANUAL)
        self.ask = patcher.start()
        self.addCleanup(patcher.stop)

    def test_gap_queries_sequence_without_asking(self):
        for case_id in "AB":
            with self.subTest(case=case_id):
                case = get_case(case_id)
                action = choose(case["question"], {"summary": case["summary"]})
                self.assertEqual(action, "sequence")
        self.ask.assert_not_called()

    def test_gap_is_the_trigger_whatever_the_source(self):
        for source, missing, expected in [
            ("serial", 3, "sequence"),
            ("synthetic replay", 0, MANUAL),
        ]:
            with self.subTest(source=source, missing_seq=missing):
                seen = {"summary": {"source": source, "missing_seq": missing}}
                self.assertEqual(choose("Any question", seen), expected)

    def test_no_gap_stays_manual(self):
        for case_id in "CD":
            with self.subTest(case=case_id):
                case = get_case(case_id)
                action = choose(case["question"], {"summary": case["summary"]})
                self.assertEqual(action, MANUAL)

    def test_empty_result_still_counts_as_queried(self):
        seen = {"summary": {"missing_seq": 1}, "sequence": []}
        self.assertEqual(choose("Any question", seen), MANUAL)

    def test_full_run_queries_once_then_asks(self):
        for case_id in "AB":
            with self.subTest(case=case_id):
                self.ask.reset_mock()
                with redirect_stdout(io.StringIO()):
                    _, seen = investigate(get_case(case_id))
                self.assertEqual(list(seen), ["summary", "sequence"])
                self.ask.assert_called_once()


if __name__ == "__main__":
    unittest.main()

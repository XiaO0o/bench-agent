"""Offline checks for the fixtures and loop, independent of the decision policy."""

import io
import unittest
from contextlib import redirect_stdout

from agent import investigate
from lab import get_case


def replay(case_id, *actions):
    steps = iter(actions)
    with redirect_stdout(io.StringIO()):
        return investigate(get_case(case_id), lambda question, seen: next(steps))


class LabTests(unittest.TestCase):
    def test_matching_summaries_need_more_evidence(self):
        a, b = get_case("A"), get_case("B")
        self.assertEqual(a["summary"], b["summary"])
        self.assertEqual(a["question"], b["question"])
        self.assertIn(44, a["sequence"])
        self.assertNotIn(44, b["sequence"])

    def test_short_path(self):
        answer, seen = replay("C", {"answer": "No data"})
        self.assertEqual(answer, "No data")
        self.assertEqual(list(seen), ["summary"])
        self.assertEqual(seen["summary"]["frames"], 0)

    def test_two_tools(self):
        _, seen = replay("D", "errors", "sequence", {"answer": "Tail byte"})
        self.assertEqual(list(seen), ["summary", "errors", "sequence"])
        self.assertEqual(seen["errors"][0]["remaining_bytes"], 1)
        self.assertEqual(seen["sequence"]["count"], 828)

    def test_unknown_or_repeated_action(self):
        for actions in [("other",), ("sequence", "sequence"), ({"answer": ""},)]:
            with self.subTest(actions=actions), self.assertRaises(ValueError):
                replay("A", *actions)

    def test_policy_cannot_edit_the_evidence(self):
        case = get_case("A")

        def tamper(question, seen):
            seen["summary"]["missing_seq"] = 0
            return {"answer": "No gap"}

        with redirect_stdout(io.StringIO()):
            _, seen = investigate(case, tamper)
        self.assertEqual(seen["summary"]["missing_seq"], 1)
        self.assertEqual(case["summary"]["missing_seq"], 1)

    def test_decision_limit(self):
        steps = iter(["sequence", "errors"])
        with redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
            investigate(get_case("A"), lambda question, seen: next(steps), max_decisions=2)


if __name__ == "__main__":
    unittest.main()

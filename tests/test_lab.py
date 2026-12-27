"""Offline checks for the loop and the practice screen, independent of the decision policy."""

import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from agent import Stopped, investigate
from lab import get_case, review, show


def numbers(case):
    """Restore the number of every arrival."""
    return [number for part in case["sequence"]
            for number in range(part["first"], part["last"] + 1)]


def printed(function, *args):
    with redirect_stdout(io.StringIO()) as screen:
        function(*args)
    return " ".join(screen.getvalue().split())


def replay(case_id, *actions):
    steps = iter(actions)
    with redirect_stdout(io.StringIO()):
        return investigate(get_case(case_id), lambda question, seen: next(steps))


class LabTests(unittest.TestCase):
    def test_matching_summaries_need_more_evidence(self):
        a, b = get_case("A"), get_case("B")
        self.assertEqual(a["summary"], b["summary"])
        self.assertEqual(a["question"], b["question"])
        self.assertIn(44, numbers(a))
        self.assertNotIn(44, numbers(b))

    def test_short_path(self):
        answer, seen = replay("C", {"answer": "No data"})
        self.assertEqual(answer, "No data")
        self.assertEqual(list(seen), ["summary"])
        self.assertEqual(seen["summary"]["frames"], 0)

    def test_two_tools(self):
        _, seen = replay("D", "errors", "sequence", {"answer": "Tail byte"})
        self.assertEqual(list(seen), ["summary", "errors", "sequence"])
        self.assertEqual(seen["errors"][0]["size"], 1)
        self.assertEqual(len(numbers(seen)), 828)

    def test_an_action_that_cannot_be_carried_out_stops_the_run(self):
        for kind, *actions in (("unknown_action", "other"), ("bad_answer", {"answer": ""}),
                               ("repeated_query", "sequence", "sequence")):
            with self.subTest(kind), self.assertRaises(Stopped) as caught:
                replay("A", *actions)
            self.assertEqual(caught.exception.kind, kind)

    def test_a_program_answers_with_findings_and_places(self):
        claims = {"late": ["arrival 5"], "repeated": ["arrival 4"]}
        self.assertEqual(replay("A", "sequence", {"answer": claims})[0], claims)
        self.assertEqual(replay("A", {"answer": {}})[0], {})
        with self.assertRaisesRegex(Stopped, "it returned .*'late': 'arrival 5'"):
            replay("A", {"answer": {"late": "arrival 5"}})

    def test_the_evidence_goes_to_whoever_wants_to_see_it(self):
        shown = []
        steps = iter(["errors", {"answer": "Tail byte"}])
        with redirect_stdout(io.StringIO()) as screen:
            investigate(get_case("D"), lambda question, seen: next(steps),
                        report=lambda name, value: shown.append(name))
        self.assertEqual((shown, screen.getvalue()), (["summary", "errors"], ""))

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
        with redirect_stdout(io.StringIO()), self.assertRaises(Stopped) as caught:
            investigate(get_case("A"), lambda question, seen: next(steps), max_decisions=2)
        self.assertEqual(caught.exception.kind, "no_answer")

    def test_the_screen_shows_places_as_an_answer_cites_them(self):
        order = printed(show, "sequence", get_case("B")["sequence"])
        self.assertIn("arrival 1 to 2 number 42 to 43 boot 1", order)
        self.assertIn("arrival 5 number 43 boot 1", order)
        self.assertIn("byte 480 48 bytes after arrival 10, bad_crc: A5 5A",
                      printed(show, "errors", get_case("M")["errors"]))
        self.assertIn("没有记录", printed(show, "errors", []))

    def test_the_review_says_when_nobody_wrote_an_answer(self):
        with patch("lab.load_answers", return_value={"A": {"claims": {}, "trap": ""}}):
            text = printed(review, "A", "Late", ["summary", "sequence"])
        self.assertTrue(text.endswith("标准答案 还没有写，由你写进 answers.json"), text)

    def test_the_review_names_the_tools_that_were_left_out(self):
        self.assertIn("还需要查 errors 标准", printed(review, "M", "Gap", ["summary", "sequence"]))
        self.assertNotIn("还需要查", printed(review, "C", "No data", ["summary"]))


if __name__ == "__main__":
    unittest.main()

"""Checks for the loop: which actions it accepts, and how long it waits."""

import time
import unittest
from threading import Event, current_thread, main_thread

from agent import Stopped, investigate, refusal, wait_for
from lab import get_case

START = {"summary": {"missing_seq": 1}}
LATER = START | {"sequence": []}  # An empty result was looked up all the same.


class RefusalTests(unittest.TestCase):
    """A policy can return anything. Only two queries and an answer can be carried out."""

    def check(self, observations, actions, expected):
        for action in actions:
            with self.subTest(action=action):
                self.assertEqual(refusal(action, observations), expected)

    def test_new_evidence_can_be_looked_up(self):
        self.check(START, ["sequence", "errors"], None)
        self.check(LATER, ["errors"], None)

    def test_the_same_evidence_is_never_looked_up_twice(self):
        self.check(LATER, ["sequence"], "repeated_query")

    def test_an_answer_with_findings_is_accepted(self):
        self.check(START, [{"answer": {"late": ["arrival 5"]}}, {"answer": {}}], None)

    def test_an_answer_in_the_wrong_form_is_refused(self):
        self.check(START, [{"answer": {"late": [5]}}, {"answer": {"lost": ["number 44"]}},
                           {"answer": "Frame 44 is late."}, {"answer": None}], "bad_answer")

    def test_anything_else_is_no_action(self):
        self.check(LATER, ["format", "summary", "", None, 5, ["sequence"], {},
                           {"query": "sequence"}], "unknown_action")


class WaitTests(unittest.TestCase):
    def test_an_action_in_time_is_returned(self):
        self.assertEqual(wait_for(lambda question, seen: seen, "Any", START, 5), START)

    def test_nobody_hurries_a_person(self):
        # A person decides in the main thread, where only Ctrl+C can interrupt.
        thread = wait_for(lambda question, seen: current_thread(), "Any", START, None)
        self.assertIs(thread, main_thread())

    def test_a_late_action_is_thrown_away(self):
        go_on, done = Event(), Event()

        def slow(question, seen):
            go_on.wait(2)
            seen["sequence"] = "changed too late"
            done.set()
            return "sequence"

        case, shown = get_case("A"), []
        before = time.perf_counter()
        with self.assertRaisesRegex(Stopped, "longer than 0.05 seconds") as caught:
            investigate(case, slow, report=lambda name, value: shown.append(name), seconds=0.05)
        self.assertLess(time.perf_counter() - before, 1)
        go_on.set()
        self.assertTrue(done.wait(5))
        self.assertEqual((caught.exception.kind, shown), ("timeout", ["summary"]))
        self.assertEqual(case, get_case("A"))

    def test_an_error_of_the_policy_comes_through(self):
        def broken(question, seen):
            raise error

        for error in (KeyError("late"), SystemExit(3), Stopped("timeout", "no reply")):
            for seconds in (None, 5):
                with self.subTest(error=error, seconds=seconds):
                    with self.assertRaises(type(error)) as caught:
                        wait_for(broken, "Any", START, seconds)
                    self.assertIs(caught.exception, error)


if __name__ == "__main__":
    unittest.main()

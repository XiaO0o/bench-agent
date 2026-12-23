"""Checks for the rules, on the development cases and a few very short recordings."""

import ast
import sys
import unittest
from pathlib import Path

import rules
from answers import load_answers
from batch import compare, run_case
from cases import CASES
from importer import read_object
from rules import (damaged_frames, decide, late_and_missing, leftover_bytes,
                   repeated_and_restarted, spread)

SEEN, KEY = read_object(CASES), load_answers()


def frames(case):
    return spread(SEEN[case]["sequence"])


class SetupTests(unittest.TestCase):
    def test_the_rules_import_nothing_from_this_project(self):
        # Otherwise they could reach a case name, a file or the answer key.
        imported = set()
        for node in ast.walk(ast.parse(Path(rules.__file__).read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                imported |= {name.name.split(".")[0] for name in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        self.assertEqual(imported - sys.stdlib_module_names - {"sensorbench"}, set())

    def test_the_segments_become_single_frames_again(self):
        self.assertEqual([frame["number"] for frame in frames("A")], [42, 43, 45, 45, 44, 46, 47])
        self.assertEqual([frame["arrival"] for frame in frames("A")], [1, 2, 3, 4, 5, 6, 7])
        self.assertEqual(frames("L")[3:5], [{"arrival": 4, "boot": 1, "number": 121},
                                            {"arrival": 5, "boot": 2, "number": 0}])
        self.assertEqual(spread([]), [])


class RuleTests(unittest.TestCase):
    """The base of the exercises. The places of a finding may come in any order."""

    findings = ()

    def check(self, found, **expected):
        self.assertIsInstance(found, dict, "Return a dict with a list for each finding.")
        for finding, places in found.items():
            self.assertIsInstance(places, list, f"Return the places of {finding} as a list.")
        self.assertEqual({finding: sorted(places) for finding, places in found.items()},
                         {finding: sorted(expected.get(finding, []))
                          for finding in self.findings})


class LateAndMissingTests(RuleTests):
    """A skipped number either arrives later, or it never does."""

    findings = ("late", "missing")

    def test_a_skipped_number_that_arrives_later_is_late(self):
        self.check(late_and_missing(frames("H")), late=["arrival 6"])

    def test_a_skipped_number_that_never_arrives_is_missing(self):
        self.check(late_and_missing(frames("I")), missing=["number 305", "number 306"])

    def test_one_gap_can_hold_both(self):
        self.check(late_and_missing(frames("J")), late=["arrival 5"],
                   missing=["number 612", "number 614"])

    def test_the_same_summary_can_mean_either(self):
        self.check(late_and_missing(frames("A")), late=["arrival 5"])
        self.check(late_and_missing(frames("B")), missing=["number 44"])

    def test_nothing_was_skipped(self):
        for case in "EKL":
            with self.subTest(case=case):
                self.check(late_and_missing(frames(case)))

    def test_no_frame_or_a_single_one(self):
        self.check(late_and_missing([]))
        self.check(late_and_missing([{"arrival": 1, "boot": 1, "number": 7}]))


class RepeatedAndRestartedTests(RuleTests):
    """A frame can arrive a second time, and the board can restart."""

    findings = ("repeated", "restarted")

    def test_a_frame_that_arrives_twice_is_repeated(self):
        self.check(repeated_and_restarted(frames("K")), repeated=["arrival 8"])

    def test_other_frames_can_come_in_between(self):
        self.check(repeated_and_restarted(frames("B")), repeated=["arrival 4", "arrival 5"])

    def test_a_late_frame_is_not_a_repeat(self):
        self.check(repeated_and_restarted(frames("A")), repeated=["arrival 4"])
        for case in "HJ":
            with self.subTest(case=case):
                self.check(repeated_and_restarted(frames(case)))

    def test_a_restart_shows_at_the_next_frame(self):
        self.check(repeated_and_restarted(frames("L")), restarted=["arrival 5"])

    def test_nothing_was_repeated_or_restarted(self):
        for case in "EFI":
            with self.subTest(case=case):
                self.check(repeated_and_restarted(frames(case)))

    def test_no_frame_or_a_single_one(self):
        self.check(repeated_and_restarted([]))
        self.check(repeated_and_restarted([{"arrival": 1, "boot": 1, "number": 7}]))


class LeftoverBytesTests(RuleTests):
    """Unreadable bytes can be part of a cut off frame, or they can be stray."""

    findings = ("cut_off", "stray_bytes")

    def found(self, case):
        return leftover_bytes(SEEN[case]["errors"], SEEN[case]["summary"]["frames"])

    def test_less_than_one_frame_at_the_end_is_cut_off(self):
        self.check(self.found("D"), cut_off=["byte 39744"])

    def test_less_than_one_frame_at_the_start_is_cut_off(self):
        self.check(self.found("F"), cut_off=["byte 0"])

    def test_bytes_between_two_frames_can_be_stray(self):
        self.check(self.found("O"), stray_bytes=["byte 240"])

    def test_a_damaged_frame_is_neither(self):
        for case in "MN":
            with self.subTest(case=case):
                self.check(self.found(case))

    def test_a_recording_without_any_frame_has_neither(self):
        # Its 480 bytes are more than one frame, and no frame lies before or after them.
        self.check(self.found("P"))

    def test_no_unreadable_bytes(self):
        for case in "ACE":
            with self.subTest(case=case):
                self.check(self.found(case))


class DamagedFramesTests(RuleTests):
    """A damaged frame did arrive. Nobody can read it, but its number is not missing."""

    findings = ("damaged", "missing")

    def found(self, case):
        order = frames(case)
        return damaged_frames(SEEN[case]["errors"], order, late_and_missing(order)["missing"])

    def test_a_damaged_frame_lies_where_a_number_was_skipped(self):
        self.check(self.found("M"), damaged=["byte 480", "arrival 11"])

    def test_another_skipped_number_stays_missing(self):
        self.check(self.found("N"), damaged=["byte 432", "arrival 10"], missing=["number 505"])

    def test_without_a_damaged_frame_every_number_stays_missing(self):
        self.check(self.found("B"), missing=["number 44"])
        self.check(self.found("I"), missing=["number 305", "number 306"])

    def test_other_unreadable_bytes_are_not_a_damaged_frame(self):
        for case in "DFOP":
            with self.subTest(case=case):
                self.check(self.found(case))

    def test_nothing_was_skipped_or_damaged(self):
        for case in "ACE":
            with self.subTest(case=case):
                self.check(self.found(case))


class DecideTests(unittest.TestCase):
    """Ask only for what is needed, and answer once that is enough."""

    def check(self, cases, queries):
        for case in cases:
            with self.subTest(case=case):
                record = run_case(SEEN[case], decide)
                self.assertEqual(record["status"], "answered", record["error"])
                self.assertEqual(compare(record["claims"], KEY[case]["claims"]), [])
                self.assertEqual(sorted(record["queries"]), queries, "what it looked up")

    def test_the_counts_can_be_enough(self):
        self.check("CEGP", [])

    def test_the_order_of_arrival_can_be_enough(self):
        self.check("ABHIJKL", ["sequence"])

    def test_the_unreadable_bytes_can_be_enough(self):
        self.check("DFO", ["errors"])

    def test_a_damaged_frame_needs_both(self):
        self.check("MN", ["errors", "sequence"])

    def test_without_a_finding_the_evidence_is_not_enough(self):
        # A count says that an interval is broken, but the order of arrival looks fine.
        case = SEEN["E"] | {"summary": SEEN["E"]["summary"] | {"excluded": 1}}
        record = run_case(case, decide)
        self.assertEqual((record["status"], record["claims"]), ("answered", {}))


if __name__ == "__main__":
    unittest.main()

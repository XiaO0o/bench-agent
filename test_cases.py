"""Checks for the case files: where each case comes from and what it keeps from a policy."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from agent import investigate
from cases import (CASES, MADE_UP, RECORDED, as_run, build_cases, count_sources, main, part_of,
                   to_json, visible)
from dataset import SIDES, leaks, load_side
from evidence import PLACES, QUESTION
from findings import CAUSES, FINDINGS
from importer import import_all
from synthetic import stream

RUNS = {result["run_key"]: result["record"] for result in import_all()}


class CaseTests(unittest.TestCase):
    """These hold for the held-out cases too. A failure names the case but not its content."""

    @classmethod
    def setUpClass(cls):
        cls.seen, cls.origins, cls.key = {}, {}, {}
        for split, (recorded, made_up, *_) in SIDES.items():
            for target, found in zip((cls.seen, cls.origins),
                                     build_cases(recorded, made_up, split)):
                target |= found
            cls.key |= load_side(split)[1]

    def test_each_file_holds_what_the_program_builds(self):
        for split, (recorded, made_up, path, _) in SIDES.items():
            with self.subTest(split):
                seen, _ = build_cases(recorded, made_up, split)
                self.assertTrue(path.read_text(encoding="utf-8") == to_json(seen))
                self.assertTrue(json.loads(to_json(seen)) == seen)

    def test_every_case_has_the_same_form(self):
        # A different form would tell a policy where the case comes from.
        self.assertEqual(len(self.seen), 24)
        for name, case in self.seen.items():
            with self.subTest(case=name):
                self.assertEqual(list(case), ["question", "summary", "sequence", "errors"])
                self.assertEqual(case["question"], QUESTION)
                self.assertEqual(list(case["summary"]), list(PLACES))
                for part in case["sequence"]:
                    self.assertEqual(list(part), ["boot", "position", "first", "last"])
                for part in case["errors"]:
                    self.assertEqual(list(part), ["offset", "size", "after", "reason", "preview"])

    def test_a_policy_never_sees_the_origin_or_the_answer(self):
        for name, case in self.seen.items():
            received, steps = [], iter(["sequence", "errors", {"answer": "Done"}])

            def watch(question, observations):
                received.append([question, observations])
                return next(steps)

            with redirect_stdout(io.StringIO()):
                investigate(case, watch)
            with self.subTest(case=name):
                self.assertEqual(list(received[-1][1]), ["summary", "sequence", "errors"])
                self.assertEqual(leaks(received, [name, *self.origins[name].values(), *FINDINGS,
                                                  *CAUSES, self.key[name]["trap"]]), [])

    def test_a_policy_sees_only_what_it_asked_for(self):
        received = []

        def watch(question, observations):
            received.append((question, list(observations)))
            return "errors" if len(received) == 1 else {"answer": "Done"}

        with redirect_stdout(io.StringIO()):
            investigate(self.seen["A"], watch)
        self.assertEqual(received, [(QUESTION, ["summary"]), (QUESTION, ["summary", "errors"])])


class PartTests(unittest.TestCase):
    """A part of a recording has to look like its own bytes, although those are not kept here."""

    def test_a_part_shows_the_same_as_its_bytes(self):
        numbers = [42, 43, 45, 45, 44, 46, 47, 60, 61, 58]
        whole = as_run(stream(numbers)) | {"run_key": "x"}
        for first in range(1, len(numbers) + 1):
            for last in range(first, len(numbers) + 1):
                with self.subTest(first=first, last=last):
                    self.assertEqual(visible(part_of(whole, first, last)),
                                     visible(as_run(stream(numbers[first - 1:last]))))

    def test_leftover_bytes_cannot_be_rebuilt(self):
        whole = as_run(stream([1, 2]) + bytes(5) + stream([3, 4, 5, 6]) + bytes(3))
        whole["run_key"] = "day0/x"
        for first, last in ((1, 2), (2, 3), (3, 4), (5, 6)):
            with self.subTest(first=first, last=last):
                with self.assertRaisesRegex(ValueError, "day0/x has leftover bytes there"):
                    part_of(whole, first, last)
        self.assertEqual(visible(part_of(whole, 4, 5))["summary"]["frames"], 2)


class OriginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seen, cls.origins = build_cases()

    def groups(self, names):
        return [self.origins[name]["group"] for name in names]

    def test_cases_and_recordings_are_counted_separately(self):
        self.assertEqual((len(self.seen), len(RECORDED), len(MADE_UP)), (16, 5, 11))
        self.assertEqual(len(set(self.groups(RECORDED))), 5)
        self.assertEqual(len(set(self.groups(MADE_UP))), 10)
        shared = [{"kind": "hardware", "group": "x"}, {"kind": "derived", "group": "x"},
                  {"kind": "synthetic", "group": "y"}, {"kind": "synthetic", "group": "y"}]
        self.assertEqual(count_sources(shared),
                         "2 recorded in 1 board boots, 2 made up from 1 templates")

    def test_a_case_stays_in_the_group_it_comes_from(self):
        self.assertEqual(*self.groups("AB"))
        self.assertEqual(self.groups("CD"), ["day7/sync-a", "day7/sync-a-v2"])
        for name, run_key in RECORDED.items():
            self.assertEqual(self.origins[name], {
                "kind": "hardware", "group": RUNS[run_key]["source_group"], "source": run_key})
        for name in MADE_UP:
            self.assertEqual(self.origins[name]["kind"], "synthetic")

    def test_no_group_is_held_out(self):
        held_out = {run["source_group"] for run in RUNS.values() if run["split"] == "held_out"}
        self.assertTrue(held_out)
        self.assertFalse(held_out & {origin["group"] for origin in self.origins.values()})

    def test_a_held_out_capture_is_refused(self):
        run_key = next(key for key, run in RUNS.items() if run["split"] == "held_out")
        with patch.dict(RECORDED, {"C": run_key}):
            with self.assertRaisesRegex(ValueError, "case C is for development, but .* held_out"):
                build_cases()


class CommandTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "cases.json"

    def run_main(self):
        with redirect_stdout(io.StringIO()) as screen:
            return main(["--output", str(self.path)]), screen.getvalue()

    def test_a_second_run_changes_nothing(self):
        for _ in range(2):
            code, text = self.run_main()
            self.assertEqual(code, 0)
            self.assertIn("16 cases: 5 recorded in 5 board boots, 11 made up from 10 temp", text)
            self.assertEqual(self.path.read_bytes(), CASES.read_bytes())

    def test_a_capture_that_cannot_be_used_is_named(self):
        broken = {"run_key": "day7/sync-a-v2", "outcome": "missing", "reason": "x does not exist"}
        results = [broken if result["run_key"] == broken["run_key"] else result
                   for result in import_all()]
        with patch("cases.import_all", return_value=results):
            code, text = self.run_main()
        self.assertEqual((code, self.path.exists()), (1, False))
        self.assertIn("case D needs day7/sync-a-v2, which is missing: x does not exist", text)
        with patch("cases.import_all", return_value=results[:1]):
            code, text = self.run_main()
        self.assertEqual((code, self.path.exists()), (1, False))
        self.assertIn("day7/sync-a-v2, which is not registered: manifest.csv does not list", text)

    def test_a_different_file_is_never_overwritten(self):
        self.path.write_text("{}\n", encoding="utf-8")
        code, text = self.run_main()
        self.assertEqual((code, self.path.read_text(encoding="utf-8")), (1, "{}\n"))
        self.assertIn("Conflict: cases.json", text)


if __name__ == "__main__":
    unittest.main()

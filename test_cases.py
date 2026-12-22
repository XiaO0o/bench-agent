"""Checks for the case file: where each case comes from and what it keeps from a policy."""

import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from agent import investigate
from answers import CAUSES, FINDINGS, load_answers
from cases import CASES, MADE_UP, RECORDED, build_cases, main, to_json
from evidence import PLACES, QUESTION
from importer import import_all

RUNS = {result["run_key"]: result["record"] for result in import_all()}


class CaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seen, cls.origins = build_cases()

    def test_the_file_holds_what_the_program_builds(self):
        self.assertEqual(CASES.read_text(encoding="utf-8"), to_json(self.seen))
        self.assertEqual(json.loads(to_json(self.seen)), self.seen)

    def test_every_case_has_the_same_form(self):
        # A different form would tell a policy where the case comes from.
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
        key = load_answers()
        for name, case in self.seen.items():
            received, steps = [], iter(["sequence", "errors", {"answer": "Done"}])

            def watch(question, observations):
                received.append([question, observations])
                return next(steps)

            with redirect_stdout(io.StringIO()):
                investigate(case, watch)
            self.assertEqual(list(received[-1][1]), ["summary", "sequence", "errors"])
            secrets = [name, *self.origins[name].values(), *FINDINGS, *CAUSES, key[name]["trap"]]
            for secret in filter(None, secrets):
                with self.subTest(case=name, secret=secret):
                    self.assertIsNone(re.search(rf"\b{re.escape(secret)}\b", json.dumps(received)))

    def test_a_policy_sees_only_what_it_asked_for(self):
        received = []

        def watch(question, observations):
            received.append((question, list(observations)))
            return "errors" if len(received) == 1 else {"answer": "Done"}

        with redirect_stdout(io.StringIO()):
            investigate(self.seen["A"], watch)
        self.assertEqual(received, [(QUESTION, ["summary"]), (QUESTION, ["summary", "errors"])])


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
            with self.assertRaisesRegex(ValueError, "case C uses .* held out"):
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

    def test_a_different_file_is_never_overwritten(self):
        self.path.write_text("{}\n", encoding="utf-8")
        code, text = self.run_main()
        self.assertEqual((code, self.path.read_text(encoding="utf-8")), (1, "{}\n"))
        self.assertIn("Conflict: cases.json", text)


if __name__ == "__main__":
    unittest.main()

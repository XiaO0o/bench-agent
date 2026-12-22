"""Checks for the first rule and the report. Diagnoses development captures only."""

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import database
from diagnose import main, report
from importer import import_all
from rules import CHECKS, judge

RUNS = {result["run_key"]: result["record"] for result in import_all()
        if result["record"]["split"] == "development"}
CLEAN = {"raw_bytes": 480, "frames": 10} | dict.fromkeys(CHECKS, 0)


class JudgeTests(unittest.TestCase):
    def check(self, changes, verdict, names):
        found, evidence = judge(CLEAN | changes)
        self.assertEqual(found, verdict)
        self.assertCountEqual(evidence, names)

    def test_an_empty_capture_is_inconclusive(self):
        # Every check is 0 here too, because there was nothing to check.
        self.check({"raw_bytes": 0, "frames": 0}, "inconclusive", ["raw_bytes", "frames"])

    def test_no_anomaly_needs_frames_and_every_check_at_zero(self):
        self.check({}, "no_anomaly", ["frames", *CHECKS])

    def test_one_problem_is_enough(self):
        for name in CHECKS:
            with self.subTest(check=name):
                self.check({name: 1}, "anomaly", [name])

    def test_every_problem_is_named(self):
        self.check({"missing_seq": 2, "excluded": 5}, "anomaly", ["missing_seq", "excluded"])

    def test_bytes_without_a_frame_are_an_anomaly(self):
        self.check({"raw_bytes": 1000, "frames": 0, "unparsed_bytes": 1000},
                   "anomaly", ["unparsed_bytes"])

    def test_a_check_that_nobody_made_has_not_passed(self):
        for name in CHECKS:
            with self.subTest(check=name):
                self.check({name: None}, "inconclusive", [name])

    def test_a_problem_counts_even_if_another_check_is_unknown(self):
        self.check({"excluded": None, "bad_crc": 3}, "anomaly", ["bad_crc"])

    def test_an_unknown_number_of_frames_is_inconclusive(self):
        self.check({"raw_bytes": None, "frames": None}, "inconclusive", ["raw_bytes", "frames"])


class ReportTests(unittest.TestCase):
    def test_development_captures(self):
        verdicts = {key: report(run).splitlines()[2].split()[-1] for key, run in RUNS.items()}
        self.assertEqual(verdicts, {
            "day7/sync-a": "inconclusive", "day7/sync-a-v2": "anomaly",
            "day9/a-first": "no_anomaly", "day9/a-reopen": "anomaly",
            "day9/b-first": "no_anomaly", "day9/b-reopen": "anomaly",
            "day11/01-b-26hz": "no_anomaly", "day11/02-b-104hz": "no_anomaly",
            "day11/03-b-52hz": "no_anomaly"})

    def test_the_empty_capture_leads_back_to_its_summary(self):
        text = " ".join(report(RUNS["day7/sync-a"]).split())
        for part in ["The recorder finished normally, but 0 bytes and 0 valid frames arrived.",
                     "That is not enough to show that the link works.",
                     "proof that the board was sending",
                     "* raw_bytes 0 capture summary: counts.raw_bytes",
                     "Evidence none, because no bytes arrived",
                     "raw: never archived",
                     "summary: results/day7/first-attempt.json",
                     RUNS["day7/sync-a"]["files"]["summary"]["sha256"]]:
            with self.subTest(part=part):
                self.assertIn(part, text)

    def test_the_second_capture_is_not_mixed_up_with_the_empty_one(self):
        text = " ".join(report(RUNS["day7/sync-a-v2"]).split())
        self.assertIn("828 valid frames arrived. Not every check is 0: "
                      "unparsed_bytes = 1 (bytes outside any valid frame).", text)
        self.assertIn("sequence arrival 1 number 941 to 1768, 828 frames, from byte 0 ", text)
        self.assertIn("errors byte 39744 1 byte at the end, incomplete: A5 ", text)
        self.assertIn("do not prove that one was lost", text)
        self.assertNotIn("Still needed", text)
        self.assertIn("* unparsed_bytes 1 capture raw_bytes - 48 * frames", text)
        self.assertEqual(text.count("*"), 3)  # One mark, the legend and the formula.
        self.assertIn("results/day7/summary.json", text)
        self.assertIn("results/day7/raw.bin", text)
        self.assertNotIn("not enough to show that the link works", text)

    def test_only_a_cut_off_frame_is_excused(self):
        for change, excused in [
            ({"offset": 0, "size": 47}, True),
            ({"offset": 0, "size": 48}, False),  # A whole frame fits in here.
            ({"offset": 39745 - 47, "size": 47}, True),
            ({"offset": 39745 - 48, "size": 48}, False),
            ({"offset": 4800, "size": 1}, False),  # Between two frames.
        ]:
            with self.subTest(change):
                run = deepcopy(RUNS["day7/sync-a-v2"])
                run["errors"][0].update(change)
                self.assertEqual("do not prove that one was lost" in " ".join(report(run).split()),
                                 excused)

    def test_a_gap_or_damage_elsewhere_is_never_excused(self):
        gap, noise = deepcopy(RUNS["day7/sync-a-v2"]), deepcopy(RUNS["day7/sync-a-v2"])
        gap["counts"]["capture", "missing_seq"]["value"] = 1
        noise["errors"].insert(0, noise["errors"][0] | {"offset": 4800, "after": 100})
        for name, run in (("gap", gap), ("noise", noise)):
            with self.subTest(name):
                self.assertNotIn("do not prove", " ".join(report(run).split()))
        self.assertIn("byte 4800 1 byte after arrival 100, ", " ".join(report(noise).split()))

    def test_leftover_bytes_are_located_without_a_byte_count(self):
        run = deepcopy(RUNS["day7/sync-a-v2"])
        run["counts"]["capture", "raw_bytes"]["value"] = None
        run["counts"]["capture", "unparsed_bytes"] = {"value": 1, "role": "raw",
                                                      "pointer": "decoded.unparsed_bytes"}
        text = " ".join(report(run).split())
        self.assertIn("byte 39744 1 byte at the end, incomplete: A5 ", text)
        self.assertIn("do not prove that one was lost", text)

    def test_a_long_list_is_cut_and_says_so(self):
        run = deepcopy(RUNS["day7/sync-a-v2"])
        run["sequence"] = [run["sequence"][0] | {"position": number} for number in range(1, 15)]
        lines = report(run).splitlines()
        self.assertEqual(sum(line.startswith("    arrival") for line in lines), 10)
        self.assertIn("    ... and 4 more", lines)

    def test_unknown_checks_are_named(self):
        run = deepcopy(RUNS["day9/a-first"])
        for name in ("missing_seq", "bad_crc"):
            del run["counts"]["capture", name]
        text = " ".join(report(run).split())
        self.assertIn("nobody counted missing_seq, bad_crc.", text)
        self.assertIn("* missing_seq unknown not stated by the source", text)
        self.assertIn("- the position and content of the bytes that could not be read", text)

    def test_a_clean_window_keeps_its_limits(self):
        text = " ".join(report(RUNS["day11/03-b-52hz"]).split())
        self.assertIn("99,465 valid frames of the measurement window arrived", text)
        self.assertIn("A frame lost before the first or after the last one would not show", text)
        self.assertNotIn("Still needed", text)

    def test_the_rule_sees_counts_and_nothing_else(self):
        with patch("diagnose.judge", return_value=("inconclusive", ["frames"])) as rule:
            report(RUNS["day7/sync-a"])
        rule.assert_called_once_with({"raw_bytes": 0, "frames": 0} | dict.fromkeys(CHECKS, 0))


class CommandTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.db"

    def call(self, run_key):
        with redirect_stdout(io.StringIO()) as output:
            code = main([run_key, "--db", str(self.path)])
        return code, output.getvalue()

    def fill(self):
        db = database.open_database(self.path)
        database.import_into(db, import_all())
        db.close()

    def test_an_empty_database_says_what_to_do(self):
        code, output = self.call("day7/sync-a")
        self.assertEqual(code, 1)
        self.assertIn("database.py import", output)

    def test_held_out_captures_are_refused(self):
        self.fill()
        with patch("diagnose.judge") as rule:
            for run_key in ("day8/stress-b", "day10/01-a-normal"):
                with self.subTest(run=run_key):
                    code, output = self.call(run_key)
                    self.assertEqual(code, 1)
                    self.assertIn("held out", output)
        rule.assert_not_called()

    def test_the_stored_run_gives_the_same_report(self):
        self.fill()
        for run_key in ("day7/sync-a", "day9/b-reopen", "day11/03-b-52hz"):
            with self.subTest(run=run_key):
                self.assertEqual(self.call(run_key), (0, report(RUNS[run_key]) + "\n"))


if __name__ == "__main__":
    unittest.main()

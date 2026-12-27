"""Checks for the first rule and for the diagnosis command. Uses development data only."""

import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import database
from answers import load_answers
from dataset import load_cases, load_frozen
from diagnose import duration, main, rows
from importer import import_all
from model import QUERIES, RESULTS, build_request
from rules import CHECKS, judge
from simulator import replay
from tests.test_model import answers

SAVED = RESULTS / "d11-opus-ab.jsonl"
CLEAN = {"raw_bytes": 480, "frames": 10} | dict.fromkeys(CHECKS, 0)
CASE_A = """\
Record    case A of dataset version 1, made up in cases.py: skip-and-repeat
Question  Did the data arrive complete and in order?
Policy    rules

1. It gets the counts
  raw_bytes       336      capture  raw: decoded.raw_bytes
  frames          7        capture  raw: decoded.frames
* missing_seq     1        capture  raw: decoded.missing_seq
* excluded        4        capture  raw: decoded.excluded
  bad_crc         0        capture  raw: decoded.bad_crc
  unparsed_bytes  0        capture  raw: decoded.unparsed_bytes
  Counts alone: anomaly, because of *

2. It looks up sequence
  arrival 1 to 2         number 42 to 43       boot 1
  arrival 3              number 45             boot 1
  arrival 4              number 45             boot 1
  arrival 5              number 44             boot 1
  arrival 6 to 7         number 46 to 47       boot 1

3. It answers after TIME
  late: A skipped number arrived after a higher one.
    Place   arrival 5: number 44 (raw: bytes 192 to 239)
    Open    The frame did arrive. Nothing here shows what held it up.
    Needed  The time at which each frame left the board, next to the time at which it
            arrived.
  repeated: The same frame arrived again.
    Place   arrival 4: number 45 (raw: bytes 144 to 191)
    Open    Nothing here shows whether the board sent it twice.
    Needed  The board's own count of the frames it sent.
"""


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


class DiagnoseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.fill(cls.folder / "full.db")

    @staticmethod
    def fill(path):
        with closing(database.open_database(path)) as db:
            database.import_into(db, import_all())

    def run_main(self, *argv, db="full.db"):
        """Return the exit code and the screen. The time a run took differs each time."""
        with redirect_stdout(io.StringIO()) as screen, redirect_stderr(screen):
            try:
                code = main([*argv, "--db", str(self.folder / db)])
            except SystemExit as stop:
                code = stop.code
        return code, re.sub(r"after [\d.]+ m?s\n", "after TIME\n", screen.getvalue())

    def test_every_step_of_a_made_up_case(self):
        self.assertEqual(self.run_main("a"), (0, CASE_A))

    def test_every_query_is_a_step_of_its_own(self):
        _, text = self.run_main("M")
        self.assertEqual(re.findall(r"^\d\. .+", text, re.MULTILINE), [
            "1. It gets the counts", "2. It looks up sequence", "3. It looks up errors",
            "4. It answers after TIME"])

    def test_every_development_case_is_answered_with_all_its_places(self):
        for name, key in load_answers().items():
            code, text = self.run_main(name)
            ending = text.split("It answers")[1].split("Sources")[0]
            with self.subTest(case=name):
                self.assertEqual(code, 0)
                found = re.findall(r"^  (\w+): |^    Place   ([\w ]+): ", ending, re.MULTILINE)
                self.assertEqual({finding or place for finding, place in found},
                                 {word for finding, places in key["claims"].items()
                                  for word in (finding, *places)})
                self.assertNotIn("never seen", text)

    def test_a_recorded_case_leads_back_to_its_files(self):
        code, text = self.run_main("D")
        self.assertEqual(code, 0)
        run = next(result["record"] for result in import_all()
                   if result["run_key"] == "day7/sync-a-v2")
        for part in (
                "Record    case D of dataset version 1, recorded from the board: day7/sync-a-v2\n",
                "Recorder  finished normally\n",
                "  raw_bytes       39745    capture  summary: counts.raw_bytes\n",
                "* unparsed_bytes  1        capture  raw_bytes - 48 * frames\n",
                "2. It looks up errors\n"
                "  byte 39744       1 byte after 828 frames, incomplete: A5\n",
                "    Place   byte 39744: 1 byte, incomplete (raw: byte 39744)\n",
                "does not prove that one was lost",
                f"  summary: results/day7/summary.json\n    present, sha256 "
                f"{run['files']['summary']['sha256']}\n",
                f"  raw: results/day7/raw.bin\n    verified, sha256 "
                f"{run['files']['raw']['sha256']}\n"):
            with self.subTest(part=part):
                self.assertIn(part, text)
        self.assertEqual(self.run_main("day7/sync-a-v2"), (0, text))

    def test_an_empty_capture_is_no_proof_that_the_link_works(self):
        code, text = self.run_main("C")
        self.assertEqual(code, 0)
        for part in ("* raw_bytes       0        capture  summary: counts.raw_bytes\n",
                     "  Counts alone: inconclusive, because of *\n",
                     "  no_bytes: Nothing was received.\n",
                     "    Needed  Proof that the board was sending, such as its own counters.\n",
                     "  summary: results/day7/first-attempt.json\n", "  raw: never archived\n"):
            with self.subTest(part=part):
                self.assertIn(part, text)
        self.assertNotIn("It looks up", text)

    def test_a_capture_does_not_have_to_be_a_case(self):
        code, text = self.run_main("day9/a-reopen")
        self.assertEqual(code, 0)
        self.assertTrue(text.startswith("Record    recorded from the board: day9/a-reopen\n"))
        self.assertIn("\n  byte 0           35 bytes after 0 frames, no_header: ", text)
        self.assertIn("\n  cut_off: ", text)

    def test_no_line_is_too_long_to_read(self):
        for name in load_answers():
            _, text = self.run_main(name)
            self.assertLessEqual(max(map(len, text.splitlines())), 100, name)

    def test_what_is_held_out_is_never_diagnosed(self):
        names = [row["case"] for row in load_frozen()["cases"] if row["split"] == "held_out"]
        runs = [result["run_key"] for result in import_all()
                if result["record"]["split"] == "held_out"]
        self.assertTrue(names and runs)
        with (patch("diagnose.run_case") as run_case, patch("diagnose.practise") as practise,
              patch("diagnose.FINAL", self.folder / "final")):
            for name in (*names, names[0].lower(), *runs):
                for policy in ("rules", "manual", "tools"):
                    code, text = self.run_main(name, "--policy", policy)
                    self.assertEqual((code, text), (1, f"Nothing was diagnosed: {name} is held "
                                                       "out until the final evaluation\n"))
        run_case.assert_not_called()
        practise.assert_not_called()

    def test_what_was_held_out_opens_once_the_final_evaluation_has_run(self):
        """Another policy stands in for the rules. A failure names a case but shows nothing."""
        (self.folder / "open").mkdir()
        (self.folder / "open" / "rules.json").write_text("{}", encoding="utf-8")
        rows = [row for row in load_frozen()["cases"] if row["split"] == "held_out"]
        with (patch("diagnose.FINAL", self.folder / "open"),
              patch("diagnose.decide", lambda question, evidence: {"answer": {}})):
            for row in rows:
                case = row["case"]
                code, text = self.run_main(case)
                self.assertEqual(code, 0, case)
                origin = {"hardware": "recorded from the board", "derived": "a part of a recording",
                          "synthetic": "made up in held_out"}[row["kind"]]
                self.assertTrue(f"case {case} of dataset version 1, {origin}: {row['source']}\n"
                                in text, case)
                self.assertTrue("The evidence is not enough." in text, case)
                self.assertEqual(self.run_main(case, "--policy", "manual")[0], 2)
                code, text = self.run_main(case, "--policy", "tools")
                self.assertEqual((code, text), (1, (
                    f"Not tested: no saved run holds an answer to {case} by the tools version. "
                    "Only live.py asks a model, and that costs money.\n")))
            question, summary = (load_cases("held_out")[1][case][part]
                                 for part in ("question", "summary"))
            message = build_request(question, {"summary": summary}, QUERIES)["messages"][0]
            lines = [{"model": "claude", "started": "2026-12-01"}, {
                "case": case, "version": "tools", "seconds": 1, "calls": [
                    {"message": message["content"], "reply": answers(), "dollars": 0.01}]}]
            (self.folder / "open" / "model-1.jsonl").write_text(
                "\n".join(map(json.dumps, lines)), encoding="utf-8")
            code, text = self.run_main(case, "--policy", "tools")
            self.assertTrue(code == 0 and "tools version, saved on 2026-12-01" in text)
            hidden = [result["run_key"] for result in import_all()
                      if result["record"]["split"] == "held_out"]
            self.assertEqual({self.run_main(run_key)[0] for run_key in hidden}, {0})

    def test_only_recorded_data_needs_the_database(self):
        self.assertEqual(self.run_main("A", db="none.db")[0], 0)
        self.assertFalse((self.folder / "none.db").exists())
        for name, wanted in (("D", "day7/sync-a-v2"), ("day9/a-reopen", "day9/a-reopen"),
                             ("sync", "sync")):
            code, text = self.run_main(name, db="empty.db")
            self.assertEqual(code, 1)
            self.assertIn(f"Nothing was diagnosed: the database has no capture {wanted}. ", text)
            self.assertIn("python3 -B bench/database.py import", text)

    def test_a_database_that_cannot_be_trusted_is_refused(self):
        self.fill(self.folder / "changed.db")
        with closing(database.open_database(self.folder / "changed.db")) as db, db:
            db.execute("UPDATE counts SET value = 829 WHERE run_key = 'day7/sync-a-v2'"
                       " AND name = 'frames'")
        (self.folder / "broken.db").write_text("This is no database. " * 99, encoding="utf-8")
        for db, reason in (("changed.db", "the source of case D differs from dataset version 1"),
                           ("broken.db", "file is not a database"),
                           ("no/such/folder.db", "unable to open database file")):
            with self.subTest(db=db):
                self.assertEqual(self.run_main("D", db=db),
                                 (1, f"Nothing was diagnosed: {reason}\n"))

    def test_a_model_that_only_gets_the_summary_says_what_it_never_saw(self):
        code, text = self.run_main("B", "--policy", "summary")
        self.assertEqual(code, 0)
        self.assertIn("Policy    claude-opus-5-6, summary version, saved on 2026-12-24, "
                      "requests: 1, dollars: 0.0111\n", text)
        self.assertTrue(text.endswith("\n\n2. It answers after TIME\n  The evidence is not enough."
                                      " It never saw: sequence, errors.\n"))

    def test_a_model_with_tools_goes_through_the_same_steps_as_the_rules(self):
        for name in ("A", "B"):
            _, rules = self.run_main(name)
            code, model = self.run_main(name, "--policy", "tools")
            with self.subTest(case=name):
                self.assertEqual(code, 0)
                self.assertIn("tools version, saved on 2026-12-24, requests: 2, ", model)
                self.assertEqual(re.sub("Policy .*", "", model), re.sub("Policy .*", "", rules))

    def test_a_saved_run_keeps_the_time_it_took(self):
        with redirect_stdout(io.StringIO()) as screen:
            main(["A", "--policy", "tools"])
        self.assertIn("3. It answers after 3.7 s\n", screen.getvalue())
        self.assertEqual([duration(seconds) for seconds in (0.000071, 0.987, 1, 12.34)],
                         ["0.07 ms", "987.00 ms", "1.0 s", "12.3 s"])

    def test_a_run_that_failed_is_shown_as_failed(self):
        head, *runs = map(json.loads, SAVED.read_text(encoding="utf-8").splitlines())
        run = next(run for run in runs if (run["case"], run["version"]) == ("A", "tools"))
        run |= {"status": "failed", "failure": "timeout", "error": "no reply within 50 seconds"}
        run["calls"][1] |= {"reply": None, "seconds": None}
        file = self.folder / "failed.jsonl"
        file.write_text(f"{json.dumps(head)}\n{json.dumps(run)}\n", encoding="utf-8")
        code, text = self.run_main("A", "--policy", "tools", "--saved", str(file))
        self.assertEqual(code, 1)
        self.assertIn("2. It looks up sequence\n  arrival 1 to 2 ", text)
        self.assertTrue(text.endswith("\n\n3. It stops without an answer after TIME\n  timeout: It "
                                      "took too long to decide.\n  no reply within 50 seconds\n"))

    def test_without_a_saved_run_the_model_counts_as_not_tested(self):
        for name, file, reason in (
                ("D", SAVED, "d11-opus-ab.jsonl holds no run of D by the tools version. "),
                ("day9/a-reopen", SAVED, "holds no run of day9/a-reopen by the tools version. "),
                ("A", self.folder / "none.jsonl", "No such file or directory"),
                ("A", self.folder / "full.db", "full.db is not a file that live.py saved. ")):
            code, text = self.run_main(name, "--policy", "tools", "--saved", str(file))
            with self.subTest(name=name, file=file.name):
                self.assertEqual((code, text.count("\n")), (1, 1))
                self.assertTrue(text.startswith("Not tested: "))
                self.assertIn(reason, text)
                self.assertIn("Only live.py asks a model, and that costs money.", text)

    def test_what_the_model_wrote_is_shown_on_request(self):
        code, text = self.run_main("P", "--policy", "tools", "--words")
        self.assertEqual(code, 0)
        self.assertIn("2. It looks up errors\n    Thinks  Checking the byte count: 480 bytes, "
                      "but zero frames", text)
        self.assertIn("3. It answers after TIME\n    Thinks  (nothing was written)\n"
                      "  no_frame: ", text)
        self.assertNotIn("Thinks", self.run_main("P", "--policy", "tools")[1])
        for policy in ("rules", "manual"):
            code, text = self.run_main("P", "--policy", policy, "--words")
            self.assertEqual((code, "--words needs a model" in text), (2, True))

    def test_the_saved_run_is_looked_for_in_every_file(self):
        head, *runs = SAVED.read_text(encoding="utf-8").splitlines()
        (self.folder / "a.jsonl").write_text("\n".join([head, runs[1]]), encoding="utf-8")
        (self.folder / "b.jsonl").write_text("\n".join([head, runs[3]]), encoding="utf-8")
        with patch("diagnose.RESULTS", self.folder):
            code, text = self.run_main("B", "--policy", "tools")
            self.assertEqual((code, "tools version, saved on 2026-12-24" in text), (0, True))
            self.assertEqual(self.run_main("D", "--policy", "tools"), (1, (
                "Not tested: no saved run holds an answer to D by the tools version. Only live.py "
                "asks a model, and that costs money.\n")))
            (self.folder / "a.jsonl").write_text("no JSON", encoding="utf-8")
            self.assertIn("Not tested: a.jsonl is not a file that live.py saved. ",
                          self.run_main("B", "--policy", "tools")[1])

    def test_a_person_can_decide_by_hand(self):
        with patch("builtins.input", side_effect=["errors", "finish", "44 is late"]):
            code, text = self.run_main("a", "--policy", "manual")
        self.assertEqual(code, 0)
        for part in ("手动练习 A", "[errors]\n  没有记录", "你的判断  44 is late",
                     "标准答案  late: arrival 5"):
            self.assertIn(part, text)
        code, text = self.run_main("day9/a-reopen", "--policy", "manual")
        self.assertEqual(code, 2)
        self.assertIn("--policy manual needs a case", text)

    def test_a_claim_without_support_does_not_look_supported(self):
        with patch("diagnose.decide", replay({"answer": {
                "hardware_fault": ["count bad_crc"], "late": ["arrival 5", "arrival 9"]}})):
            code, text = self.run_main("A")
        self.assertEqual(code, 0)
        for part in ("    Place   count bad_crc: 0 (raw: decoded.bad_crc)\n"
                     "    Wrong   This is a cause, and a recording never shows a cause.\n",
                     "    Place   arrival 5: never seen (raw: bytes 192 to 239)\n"
                     "    Place   arrival 9: never seen (that many frames never arrived)\n"):
            self.assertIn(part, text)

    def test_a_long_list_is_cut_and_says_so(self):
        part = {"boot": 1, "position": 1, "first": 5, "last": 5}
        lines = rows("sequence", [part] * 14)
        self.assertEqual((len(lines), lines[-1]), (11, "  ... and 4 more"))
        self.assertEqual(rows("sequence", [part] * 10), [lines[0]] * 10)
        self.assertEqual(rows("errors", []), ["  nothing"])

    def test_nothing_that_could_use_a_network_is_loaded(self):
        code = "import sys, diagnose; print({'live', 'anthropic'} & set(sys.modules))"
        done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True,
                              encoding="utf-8", cwd=Path(database.__file__).parent)
        self.assertEqual(done.stdout, "set()\n", done.stderr)


if __name__ == "__main__":
    unittest.main()

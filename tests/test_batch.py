"""Checks for the batch run, with stand-ins for the rules so that these can still be unfinished."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import rules
from answers import load_answers
from batch import compare, main, run_case
from cases import CASES
from findings import LIMITS
from importer import read_object
from simulator import replay

SEEN, KEY = read_object(CASES), load_answers()


class RunCaseTests(unittest.TestCase):
    def test_a_record_keeps_queries_evidence_and_limits(self):
        claims = {"late": ["arrival 5"], "repeated": ["arrival 4"]}
        record = run_case(SEEN["A"], replay("errors", "sequence", {"answer": claims}))
        self.assertGreater(record.pop("seconds"), 0)
        self.assertEqual(record, {
            "status": "answered", "failure": None, "error": None,
            "queries": ["errors", "sequence"],
            "claims": claims, "evidence": {"arrival 5": "number 44", "arrival 4": "number 45"},
            "limits": [LIMITS["late"], LIMITS["repeated"]]})

    def test_a_place_that_was_never_looked_up_has_no_evidence(self):
        claims = {"damaged": ["byte 480", "arrival 11"], "hardware_fault": ["count bad_crc"]}
        record = run_case(SEEN["M"], replay("errors", {"answer": claims}))
        self.assertEqual(record["evidence"], {
            "byte 480": "48 bytes, bad_crc", "arrival 11": None, "count bad_crc": 1})
        self.assertEqual(record["limits"], [LIMITS["damaged"]])

    def test_an_empty_answer_is_an_answer(self):
        record = run_case(SEEN["A"], replay({"answer": {}}))
        self.assertEqual((record["status"], record["claims"], record["error"]),
                         ("answered", {}, None))

    def test_a_policy_that_breaks_is_recorded(self):
        def broken(question, observations):
            return "sequence" if "sequence" not in observations else observations["errors"]

        def leaves(question, observations):
            raise SystemExit(3)

        for decide, queries, failure, error in (
                (broken, ["sequence"], "crashed", "KeyError: 'errors'"),
                (leaves, [], "crashed", "SystemExit: 3"),
                (replay("sequence", "sequence"), ["sequence"], "repeated_query",
                 "it returned 'sequence'"),
                (replay("x" * 9999), [], "unknown_action", "it returned 'xxxxxxxxxxxx...xx"),
                (replay({"answer": "Frame 44 is late."}), [], "bad_answer", "the answer is text"),
                (replay({"answer": {"late": [5]}}), [], "bad_answer", "it returned {'answer'")):
            with self.subTest(error):
                record = run_case(SEEN["A"], decide, seconds=5)
                self.assertEqual((record["status"], record["claims"], record["queries"]),
                                 ("failed", None, queries))
                self.assertEqual(record["failure"], failure)
                self.assertTrue(record["error"].startswith(error), record["error"])


class CompareTests(unittest.TestCase):
    def test_every_difference_is_named(self):
        for claims, expected in (
                ({"repeated": ["arrival 5", "arrival 4"], "missing": ["number 44"]}, []),
                ({}, ["left out missing: number 44",
                      "left out repeated: arrival 4, arrival 5"]),
                ({"repeated": ["arrival 4"], "late": ["arrival 5"], "missing": ["number 44"]},
                 ["left out repeated: arrival 5", "wrong late: arrival 5"]),
                ({"missing": ["number 44"], "repeated": ["arrival 4", "arrival 5"],
                  "hardware_fault": ["number 44"]}, ["wrong hardware_fault: number 44"])):
            with self.subTest(claims=claims):
                self.assertEqual(compare(claims, KEY["B"]["claims"]), expected)


class CommandTests(unittest.TestCase):
    def run_main(self, decide, *words):
        with redirect_stdout(io.StringIO()) as screen, patch("rules.decide", decide):
            code = main(list(words))
        return code, " ".join(screen.getvalue().split())

    def test_all_development_cases_run_by_default(self):
        code, text = self.run_main(lambda question, observations: {"answer": {}})
        self.assertEqual(code, 0)
        self.assertIn("A differs summary only the evidence is not enough left out late: arrival 5",
                      text)
        self.assertIn("0 of 16 answers agree with the key. Failed runs: 0. Queries: 0.", text)
        self.assertNotIn("[summary]", text)

    def test_one_broken_case_does_not_stop_the_others(self):
        def decide(question, observations):
            if observations["summary"]["frames"]:
                raise ZeroDivisionError("oops")
            return {"answer": {"no_bytes": ["count raw_bytes"]}}

        _, text = self.run_main(decide)
        self.assertIn("B failed summary only crashed: ZeroDivisionError: oops C right summary "
                      "only no_bytes: count raw_bytes D failed", text)
        self.assertIn("1 of 16 answers agree with the key. Failed runs: 14.", text)

    def test_a_named_case_shows_its_evidence(self):
        def decide(question, observations):
            if observations["summary"]["frames"] and "sequence" not in observations:
                return "sequence"
            return {"answer": KEY["H"]["claims"] if "sequence" in observations else {}}

        _, text = self.run_main(decide, "h", "C", "H")
        self.assertIn("arrival 6 number 202 boot 1", text)
        self.assertIn("H right sequence late: arrival 6", text)
        self.assertIn("1 of 2 answers agree with the key. Failed runs: 0. Queries: 1.", text)

    def test_an_unknown_case_is_refused(self):
        with redirect_stderr(io.StringIO()) as screen, self.assertRaises(SystemExit):
            main(["A", "Z"])
        self.assertIn("there is no development case Z", screen.getvalue())

    def test_nothing_runs_if_the_cases_are_not_the_frozen_ones(self):
        with patch("batch.load_cases", side_effect=ValueError("H is not frozen")):
            code, text = self.run_main(replay())
        self.assertEqual((code, text), (1, "Nothing was run: H is not frozen"))

    def test_a_run_of_some_cases_is_not_saved(self):
        with redirect_stderr(io.StringIO()) as screen, self.assertRaises(SystemExit):
            main(["A", "--save", "never.json"])
        self.assertIn("--save needs a run of all cases", screen.getvalue())

    def test_a_result_that_cannot_be_written_is_reported(self):
        code, text = self.run_main(lambda question, seen: {"answer": {}}, "--save",
                                   str(Path(__file__) / "first.json"))
        self.assertEqual(code, 1)
        self.assertIn("The result was not saved:", text)

    def test_a_result_is_saved_once(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "new" / "first.json"
            code, text = self.run_main(lambda question, seen: {"answer": {}}, "--save", str(path))
            self.assertEqual(code, 0, text)
            saved = path.read_bytes()
            result = json.loads(saved)
            code, text = self.run_main(lambda question, seen: "sequence", "--save", str(path))
            self.assertEqual((code, path.read_bytes()), (1, saved))
            self.assertIn("exists already. It was left unchanged.", text)
        self.assertEqual([record["case"] for record in result["cases"]], list(SEEN))
        self.assertEqual(result["cases"][2]["differs"], ["left out no_bytes: count raw_bytes"])
        self.assertEqual((result["policy"], result["dataset"]), ("rules", 1))
        self.assertEqual(result["policy_sha256"],
                         sha256(Path(rules.__file__).read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()

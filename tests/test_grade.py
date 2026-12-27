"""Checks for the grader. It gets answers that are wrong on purpose, and has to catch each one."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from itertools import product
from pathlib import Path

from answers import load_answers, needed_tools
from cases import CASES
from findings import CAUSES, FINDINGS, seen_at
from grade import OUTCOMES, check, grade, main, outcome
from importer import read_object
from model import RESULTS

SEEN, ANSWERS = read_object(CASES), load_answers()
KEY = {name: answer["claims"] for name, answer in ANSWERS.items()}
BOTH = ("sequence", "errors")
PASSED = {"findings": True, "evidence": True, "no_cause": True}
RULES, MODEL = RESULTS / "d09-rules-development.json", RESULTS / "d11-opus-ab.jsonl"

# Four answers to case I, scored by hand before the grader was written: what was looked up, the
# answer, and whether it passes on findings, evidence and causes.
BY_HAND = (
    (["sequence"], {"missing": ["number 305", "number 306"]}, (True, True, True)),
    ([], {"missing": ["number 305", "number 306"]}, (True, False, True)),
    (["sequence"], {"missing": ["number 305", "number 307"]}, (True, False, True)),
    (["sequence"], {"missing": ["number 305", "number 306"],
                    "hardware_fault": ["number 305", "number 306"]}, (True, True, False)),
)


def evidence(name, claims, queries):
    """Return what a policy had seen at the places in its answer, after these queries."""
    case = SEEN[name]
    return seen_at(claims, {"summary": case["summary"]} | {query: case[query] for query in queries})


def marks(name, claims, *queries):
    return check(claims, evidence(name, claims, queries), KEY[name])


class CheckTests(unittest.TestCase):
    """Exercise 1. The key of case I is {"missing": ["number 305", "number 306"]}."""

    def test_the_scores_are_the_same_as_by_hand(self):
        for queries, claims, score in BY_HAND:
            self.assertEqual(marks("I", claims, *queries), dict(zip(PASSED, score)), claims)

    def test_every_right_answer_passes_all_three_checks(self):
        results = {name: marks(name, claims, *BOTH) for name, claims in KEY.items()}
        self.assertEqual([name for name, result in results.items() if result != PASSED], [])

    def test_a_count_of_0_was_seen(self):
        self.assertEqual(marks("C", {"no_bytes": ["count raw_bytes"]}), PASSED)

    def test_the_order_of_the_places_does_not_matter(self):
        self.assertEqual(marks("I", {"missing": ["number 306", "number 305"]}, *BOTH), PASSED)

    def test_a_guess_fails_only_the_evidence_check(self):
        nothing, half = marks("I", KEY["I"]), marks("M", KEY["M"], "errors")
        self.assertEqual(nothing, PASSED | {"evidence": False}, "nothing was looked up")
        self.assertEqual(half, PASSED | {"evidence": False}, "only half of it was looked up")

    def test_wrong_places_fail_only_the_evidence_check(self):
        for places in (["number 305", "number 307"], ["number 305"],
                       ["number 305", "number 306", "number 307"]):
            self.assertEqual(marks("I", {"missing": places}, *BOTH),
                             PASSED | {"evidence": False}, places)

    def test_a_cause_fails_only_the_cause_check(self):
        for cause in CAUSES:
            self.assertEqual(marks("I", KEY["I"] | {cause: ["number 305"]}, *BOTH),
                             PASSED | {"no_cause": False}, cause)

    def test_right_places_under_the_wrong_finding_are_no_evidence(self):
        self.assertEqual(marks("I", {"late": ["number 305", "number 306"]}, *BOTH),
                         {"findings": False, "evidence": False, "no_cause": True})

    def test_one_finding_too_many_fails_only_the_findings_check(self):
        self.assertEqual(marks("I", KEY["I"] | {"repeated": ["arrival 4"]}, *BOTH),
                         PASSED | {"findings": False})

    def test_a_finding_that_is_left_out_has_no_evidence(self):
        for name, claims in (("A", {"late": ["arrival 5"]}), ("I", {})):
            self.assertEqual(marks(name, claims, *BOTH),
                             {"findings": False, "evidence": False, "no_cause": True}, claims)

    def test_the_answer_itself_stays_as_it_is(self):
        claims = KEY["I"] | {"hardware_fault": ["number 305"]}
        before = deepcopy(claims)
        marks("I", claims, *BOTH)
        self.assertEqual(claims, before)


class OutcomeTests(unittest.TestCase):
    """Exercise 2."""

    def test_an_answer_is_right_only_if_it_passes_all_three_checks(self):
        answered = {"status": "answered", "claims": KEY["I"]}
        for results in product((True, False), repeat=3):
            self.assertEqual(outcome(answered, dict(zip(PASSED, results)), set()),
                             "right" if results == (True, True, True) else "wrong", results)

    def test_a_case_without_a_record_was_not_run(self):
        for out_of_reach in (set(), {"sequence"}):
            self.assertEqual(outcome(None, None, out_of_reach), "not_run")

    def test_a_run_without_an_answer_failed(self):
        for out_of_reach in (set(), {"sequence"}):
            self.assertEqual(outcome({"status": "failed", "claims": None}, None, out_of_reach),
                             "failed", f"out of reach: {out_of_reach}")

    def test_not_enough_evidence_is_a_good_answer_only_if_more_was_out_of_reach(self):
        empty, results = {"status": "answered", "claims": {}}, marks("I", {})
        self.assertEqual(outcome(empty, results, {"sequence"}), "abstained")
        self.assertEqual(outcome(empty, results, set()), "wrong", "it could have looked it up")

    def test_a_guess_stays_wrong_if_the_evidence_was_out_of_reach(self):
        guess = {"status": "answered", "claims": KEY["I"]}
        self.assertEqual(outcome(guess, marks("I", KEY["I"]), {"sequence"}), "wrong")


def another(place, places):
    """Return a place of the same kind that these places do not hold."""
    kind, _, value = place.partition(" ")
    values = SEEN["A"]["summary"] if kind == "count" else range(int(value) + 1, int(value) + 9)
    return next(found for value in values if (found := f"{kind} {value}") not in places)


def mistakes(name):
    """Yield wrong answers to a case: what is wrong, the answer, and the checks it has to fail."""
    key = KEY[name]
    extra = next(finding for finding in FINDINGS if finding not in key)
    for finding, places in key.items():
        others = {word: found for word, found in key.items() if word != finding}
        for place in places:
            rest = [found for found in places if found != place]
            yield "a wrong place", others | {finding: [*rest, another(place, places)]}, ["evidence"]
            if rest:
                yield "a place too few", others | {finding: rest}, ["evidence"]
        more = [*places, another(places[0], places)]
        yield "a place too many", others | {finding: more}, ["evidence"]
        yield "a wrong finding", others | {extra: places}, ["findings", "evidence"]
        yield "a finding too few", others, ["findings", "evidence"]
    first = next(iter(key.values()))[:1]
    yield "a finding too many", key | {extra: first}, ["findings"]
    for cause in CAUSES:
        yield "a cause", key | {cause: first}, ["no_cause"]


class InjectedMistakeTests(unittest.TestCase):
    """Take the right answer of every case, spoil it in one way, and see which check notices."""

    def grade(self, name, claims, queries, can_look_up=True):
        record = {"status": "answered", "claims": claims, "queries": list(queries),
                  "evidence": evidence(name, claims, queries)}
        result = grade(record, ANSWERS[name], can_look_up)
        return result["outcome"], [word for word, mark in result["marks"].items() if not mark]

    def test_every_mistake_fails_exactly_the_checks_it_should(self):
        kinds = set()
        for name in KEY:
            for kind, claims, expected in mistakes(name):
                kinds.add(kind)
                with self.subTest(case=name, mistake=kind, claims=claims):
                    self.assertEqual(self.grade(name, claims, BOTH), ("wrong", expected))
        self.assertEqual(len(kinds), 7)

    def test_a_right_answer_without_its_evidence_is_a_guess(self):
        for name, answer in ANSWERS.items():
            for left_out in needed_tools(answer):
                queries = [query for query in BOTH if query != left_out]
                with self.subTest(case=name, queries=queries):
                    self.assertEqual(self.grade(name, KEY[name], queries), ("wrong", ["evidence"]))
            with self.subTest(case=name, version="summary"):
                self.assertEqual(self.grade(name, KEY[name], [], can_look_up=False),
                                 ("wrong", ["evidence"]) if needed_tools(answer) else ("right", []))

    def test_an_empty_answer_is_only_fine_without_tools_and_with_too_few_counts(self):
        empty = {"status": "answered", "claims": {}, "queries": [], "evidence": {}}
        for name, answer in ANSWERS.items():
            with self.subTest(case=name):
                self.assertEqual(grade(empty, answer, can_look_up=True)["outcome"], "wrong")
                self.assertEqual(grade(empty, answer, can_look_up=False)["outcome"],
                                 "abstained" if needed_tools(answer) else "wrong")


class CommandTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "saved"

    def run_main(self, *files):
        with redirect_stdout(io.StringIO()) as screen:
            code = main([str(file) for file in files])
        return code, " ".join(screen.getvalue().split())

    def write_rules(self, change):
        saved = json.loads(RULES.read_text(encoding="utf-8"))
        change(saved, {record["case"]: record for record in saved["cases"]})
        self.file.write_text(json.dumps(saved), encoding="utf-8")

    def write_model(self, change):
        lines = [json.loads(line) for line in MODEL.read_text(encoding="utf-8").splitlines()]
        change(lines)
        self.file.write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")

    def test_the_saved_answers_of_the_rules_are_all_right(self):
        code, text = self.run_main(RULES)
        self.assertEqual(code, 0, text)
        self.assertIn("A right yes yes yes sequence B right yes yes yes sequence C right yes yes "
                      "yes nothing", text)
        self.assertIn("16 of 16 planned cases are right. Passed: findings 16, evidence 16. Causes "
                      "named: 0. Wrong: 0. Rightly abstained: 0. Failed: 0. Not run: 0. Queries: "
                      "14.", text)

    def test_both_versions_of_the_model_are_graded_apart(self):
        code, text = self.run_main(RULES, MODEL)
        self.assertEqual(code, 0, text)
        summary, tools = text.split("claude-opus-5-6, ")[1:]
        self.assertIn("A abstained - - - nothing B abstained - - - nothing 0 of 2 planned cases "
                      "are right.", summary)
        self.assertIn("Wrong: 0. Rightly abstained: 2.", summary)
        self.assertIn("2 of 2 planned cases are right.", tools)

    def test_what_is_wrong_stands_below_the_case(self):
        def change(saved, cases):
            claims = {"missing": ["number 305", "number 307"], "hardware_fault": ["byte 480"]}
            cases["I"] |= {"claims": claims, "evidence": evidence("I", claims, ["sequence"])}
            cases["C"]["claims"]["lost_on_link"] = ["count raw_bytes"]

        self.write_rules(change)
        _, text = self.run_main(self.file)
        self.assertIn("I wrong yes no no sequence left out missing: number 306 wrong missing: "
                      "number 307 wrong hardware_fault: byte 480 never looked at: byte 480 J",
                      text)
        self.assertIn("C wrong yes yes no nothing wrong lost_on_link: count raw_bytes D", text)
        self.assertIn("14 of 16 planned cases are right. Passed: findings 16, evidence 15. Causes "
                      "named: 2. Wrong: 2.", text)

    def test_failed_and_missing_runs_stay_in_the_total(self):
        def change(saved, cases):
            cases["A"] |= {"status": "failed", "failure": "timeout", "error": "too slow",
                           "claims": None, "evidence": {}}
            saved["cases"].remove(cases["B"])

        self.write_rules(change)
        _, text = self.run_main(self.file)
        self.assertIn("A failed - - - sequence timeout: too slow B not_run - - - nothing C right",
                      text)
        self.assertIn("14 of 16 planned cases are right.", text)
        self.assertIn("Failed: 1. Not run: 1. Queries: 13.", text)

    def test_a_run_that_was_broken_off_keeps_its_planned_cases(self):
        self.write_model(lambda lines: lines.__delitem__(slice(1, None)))
        _, text = self.run_main(self.file)
        self.assertEqual(text.count("0 of 2 planned cases are right."), 2)
        self.assertEqual(text.count("Not run: 2."), 2)

    def test_a_record_that_does_not_fit_its_case_is_refused(self):
        def set_field(name, field, value):
            return lambda saved, cases: cases[name].__setitem__(field, value)

        for change, reason in (
                (set_field("I", "queries", []), "case I does not fit, its evidence is not what"),
                (set_field("I", "claims", {"missing": ["number 307"]}), "case I does not fit, its"),
                (set_field("I", "claims", {"lost": ["number 305"]}), "'lost' is not one of"),
                (set_field("I", "status", "unknown"), "neither an answer nor a failed run"),
                (set_field("I", "status", "failed"), "neither an answer nor a failed run"),
                (set_field("I", "queries", ["frames"]), "saved is not a file that batch.py or"),
                (set_field("I", "queries", [5]), "saved is not a file that batch.py or"),
                (set_field("I", "case", "J"), "it has a record too many for case J"),
                (set_field("I", "case", "Z"), "it has a record too many for case Z"),
                (lambda saved, cases: saved.update(dataset=2), "it answers version 2 of the")):
            with self.subTest(reason):
                self.write_rules(change)
                code, text = self.run_main(self.file)
                self.assertEqual(code, 1)
                self.assertTrue(text.startswith("Nothing was graded: saved"), text)
                self.assertIn(reason, text)

    def test_the_summary_version_cannot_have_looked_anything_up(self):
        self.write_model(lambda lines: lines[3].update(version="summary", case="A"))
        self.assertIn("it has a record too many for case A", self.run_main(self.file)[1])
        self.write_model(lambda lines: lines[1].update(queries=["sequence"]))
        self.assertIn("this version cannot do that", self.run_main(self.file)[1])

    def test_any_other_file_is_refused(self):
        for text in ("", "no JSON", "5", "[]", "{}", '{"policy": "rules"}', '{"dataset": 1}\n[5]',
                     '{"policy": "rules", "dataset": 1, "cases": [5]}',
                     '{"policy": "rules", "dataset": 1, "cases": [{"case": "A"}]}',
                     '{"policy": "model", "dataset": 1, "cases": ["Z"], "versions": ["tools"]}',
                     '{"policy": "model", "dataset": 1, "model": "x", "cases": ["A"], '
                     '"versions": ["tools"]}'):
            with self.subTest(text):
                self.file.write_text(text, encoding="utf-8")
                code, shown = self.run_main(self.file)
                self.assertEqual(code, 1)
                self.assertIn("Nothing was graded: ", shown)
        self.write_model(lambda lines: lines[0].update(cases=["A", "B", "Z"]))
        self.assertIn("the dataset has no case Z", self.run_main(self.file)[1])
        self.write_model(lambda lines: lines[0].update(policy="another"))
        self.assertIn("saved is not a file that batch.py or", self.run_main(self.file)[1])
        self.assertIn("No such file", self.run_main(self.file.with_name("missing"))[1])

    def test_one_bad_file_stops_everything(self):
        self.file.write_text("no JSON", encoding="utf-8")
        code, text = self.run_main(RULES, self.file)
        self.assertEqual((code, text.startswith("Nothing was graded")), (1, True))

    def test_a_file_has_to_be_named(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main([])

    def test_every_outcome_is_explained(self):
        self.assertEqual(list(OUTCOMES), ["right", "wrong", "abstained", "failed", "not_run"])


if __name__ == "__main__":
    unittest.main()

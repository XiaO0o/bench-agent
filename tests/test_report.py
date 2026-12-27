"""Checks for the comparison of all methods. Nothing here needs a network."""

import csv
import io
import json
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

from batch import run_case
from dataset import load_cases
from grade import OUTCOMES
from model import QUERIES, VERSIONS, offer
from report import REPORTS, RESULTS, effect, main, read_rows, same_cases, tally
from rules import decide

FIRST_RUN = RESULTS / "d11-opus-ab.jsonl"
SUMMARY, TOOLS, REWORDED = (f"claude-opus-5-6, {name} version"
                            for name in ("summary", "tools", "reworded"))
WORDS = offer(sequence="One.", errors="Two | more.")  # Made up, to test the report.
_, SEEN, KEY = load_cases()


def rows(**methods):
    """Make rows such as rows(rules="A right, B wrong")."""
    return [{"method": method, "case": case, "outcome": outcome} for method, text in methods.items()
            for case, outcome in (part.split() for part in text.split(", "))]


def counts(planned, **others):
    return {"planned": planned} | dict.fromkeys(OUTCOMES, 0) | others


class TallyTests(unittest.TestCase):
    """Exercise 1."""

    def test_the_cases_of_one_method_are_counted(self):
        self.assertEqual(tally(rows(rules="A right, B wrong, C right")),
                         {"rules": counts(3, right=2, wrong=1)})

    def test_a_case_without_an_answer_stays_in_the_total(self):
        self.assertEqual(tally(rows(model="A right, B failed, C not_run, D not_run, E abstained")),
                         {"model": counts(5, right=1, failed=1, not_run=2, abstained=1)})

    def test_an_outcome_that_never_happened_is_there_as_0(self):
        self.assertEqual(set(tally(rows(rules="A right"))["rules"]), {"planned", *OUTCOMES})

    def test_each_method_has_its_own_counts(self):
        mixed = rows(rules="A right", model="A wrong") + rows(rules="B right", model="B not_run")
        self.assertEqual(tally(mixed), {"rules": counts(2, right=2),
                                        "model": counts(2, wrong=1, not_run=1)})

    def test_the_methods_keep_the_order_of_the_rows(self):
        self.assertEqual(list(tally(rows(tools="A right", rules="A right", counts="A wrong"))),
                         ["tools", "rules", "counts"])

    def test_no_rows_give_no_methods(self):
        self.assertEqual(tally([]), {})

    def test_the_rows_stay_as_they_are(self):
        given = rows(rules="A right, B wrong", model="A not_run, B failed")
        before = deepcopy(given)
        tally(given)
        self.assertEqual(given, before)


class SameCasesTests(unittest.TestCase):
    """Exercise 2."""

    def test_a_case_that_one_method_did_not_run_is_left_out(self):
        self.assertEqual(same_cases(rows(rules="A right, B right, C wrong",
                                         model="A right, B not_run, C right")), ["A", "C"])

    def test_every_other_outcome_is_a_run(self):
        self.assertEqual(same_cases(rows(rules="A right, B right, C right, D right",
                                         model="A right, B wrong, C abstained, D failed")),
                         ["A", "B", "C", "D"])

    def test_a_case_without_a_row_for_one_method_is_left_out(self):
        for given in (rows(rules="A right, B right", model="B right"),
                      rows(model="B right", rules="A right, B right")):
            self.assertEqual(same_cases(given), ["B"])

    def test_three_methods_have_to_run_it(self):
        self.assertEqual(same_cases(rows(rules="A right, B right, C right",
                                         summary="A not_run, B abstained, C abstained",
                                         tools="A right, B right, C not_run")), ["B"])

    def test_a_method_that_ran_nothing_leaves_no_case(self):
        self.assertEqual(same_cases(rows(rules="A right, B right", model="A not_run, B not_run")),
                         [])

    def test_the_cases_keep_the_order_of_the_rows(self):
        self.assertEqual(same_cases(rows(rules="C right, A right, B right",
                                         model="A right, B right, C right")), ["C", "A", "B"])

    def test_one_method_alone_and_no_rows(self):
        self.assertEqual(same_cases(rows(rules="A right, B not_run, C failed")), ["A", "C"])
        self.assertEqual(same_cases([]), [])


def ended(outcome, looked_up="", needs="errors"):
    """Make the row of a case. Unless something else is said, it needs the errors only."""
    return {"outcome": outcome, "needs": needs, "looked_up": looked_up}


class EffectTests(unittest.TestCase):
    """What counts as better is fixed before the change is tried out."""

    def check(self, expected, *pairs):
        for before, after in pairs:
            with self.subTest(before=before, after=after):
                self.assertEqual(effect(before, after), expected)

    def test_saving_a_query_that_was_not_needed_is_better(self):
        self.check("better",
                   (ended("right", "sequence + errors"), ended("right", "errors")),
                   (ended("right", "errors", "counts"), ended("right", "", "counts")),
                   (ended("right", "errors + sequence", "counts"),
                    ended("right", "sequence", "counts")))

    def test_one_more_query_that_was_not_needed_is_worse(self):
        self.check("worse",
                   (ended("right", "errors"), ended("right", "sequence + errors")),
                   (ended("right", "", "counts"), ended("right", "sequence", "counts")))

    def test_as_many_of_them_are_the_same(self):
        self.check("same",
                   (ended("right", "errors"), ended("right", "errors")),
                   (ended("right", "sequence", "counts"), ended("right", "errors", "counts")),
                   (ended("right", "", "counts"), ended("right", "", "counts")))

    def test_a_new_right_answer_is_better_whatever_it_looked_up(self):
        for outcome in ("wrong", "failed"):
            self.check("better",
                       (ended(outcome, "errors"), ended("right", "sequence + errors")),
                       (ended(outcome, "sequence + errors"), ended("right", "errors")),
                       (ended(outcome, "errors"), ended("right", "errors")))

    def test_losing_a_right_answer_is_worse_even_if_it_saves_a_query(self):
        for outcome in ("wrong", "failed"):
            self.check("worse",
                       (ended("right", "sequence + errors"), ended(outcome, "errors")),
                       (ended("right", "sequence + errors"), ended(outcome)),
                       (ended("right", "errors"), ended(outcome, "errors")))

    def test_an_answer_that_is_not_right_gets_no_better_by_being_cheap(self):
        self.check("same",
                   (ended("wrong", "sequence + errors"), ended("wrong", "errors")),
                   (ended("wrong", "errors"), ended("failed", "sequence + errors")),
                   (ended("failed", "sequence + errors"), ended("wrong")))

    def test_the_rows_stay_as_they_are(self):
        before, after = ended("right", "sequence + errors"), ended("right", "errors")
        copies = deepcopy([before, after])
        effect(before, after)
        self.assertEqual([before, after], copies)


class ReportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.saved, self.folder = Path(folder.name, "saved"), Path(folder.name, "new", "reports")
        self.saved.mkdir()

    def run_main(self, words=WORDS):
        """Return the exit code, the screen, the table by method and case, and the report."""
        with redirect_stdout(io.StringIO()) as screen, patch("report.RESULTS", self.saved), \
                patch.dict("report.VERSIONS", reworded=words):
            code = main(["--folder", str(self.folder)])
        table = self.folder / "development.csv"
        with table.open(encoding="utf-8", newline="") if table.exists() else io.StringIO() as file:
            found = {(row["method"], row["case"]): row for row in csv.DictReader(file)}
        report = self.folder / "development.md"
        return (code, " ".join(screen.getvalue().split()), found,
                report.read_text(encoding="utf-8") if report.exists() else "")

    def save(self, name, change=lambda lines: lines):
        """Write a changed copy of the first real run."""
        lines = [json.loads(line) for line in FIRST_RUN.read_text(encoding="utf-8").splitlines()]
        text = "\n".join(map(json.dumps, change(lines)))
        (self.saved / name).write_text(text, encoding="utf-8")

    def save_made_up(self, name, cases, day, answers, reworded=None):
        """Write a run in which the summary version abstains and the others act as told."""
        head = json.loads(FIRST_RUN.read_text(encoding="utf-8").splitlines()[0])
        acts = {"summary": lambda *evidence: {"answer": {}}, "tools": answers}
        acts |= {"reworded": reworded} if reworded else {}
        lines = [head | {
            "cases": cases, "started": f"{day}T10:00:00+00:00", "versions": list(acts),
            "tools": {version: list(offered.values()) for version, offered in (
                ("summary", {}), ("tools", QUERIES), ("reworded", WORDS)) if version in acts}}]
        for version, act in acts.items():
            lines += [run_case(SEEN[case], act) | {
                "case": case, "version": version, "calls": [], "seconds": seconds}
                for seconds, case in enumerate(cases)]
        self.save(name, lambda _: lines)

    def lines_below(self, report, title):
        """Return the cells of the first table below a title, by method."""
        table = report.split(f"\n## {title}\n")[1].split("\n| --- |", 1)[1].split("\n\n")[0]
        cells = [line.strip("| ").split(" | ") for line in table.splitlines()[1:]]
        return {method: rest for method, *rest in cells}

    def test_the_scores_can_be_counted_again_from_the_table(self):
        self.save("first.jsonl")
        code, text, found, report = self.run_main()
        self.assertEqual((code, len(found)), (0, 64), text)
        ended = Counter((method, row["outcome"]) for (method, _), row in found.items())
        score, effort = (self.lines_below(report, title) for title in ("Score", "What it took"))
        for method in ("rules", SUMMARY, TOOLS):
            with self.subTest(method):
                mine = [row for (name, _), row in found.items() if name == method]
                self.assertEqual(effort[method][:4], [
                    str(sum(int(row["queries"] or 0) for row in mine)), "0",
                    str(sum(int(row["requests"] or 0) for row in mine)),
                    f"{sum(float(row['dollars'] or 0) for row in mine):.4f}"])
                self.assertIn(f"\n| {method} | {ended[method, 'right']}/{len(mine)} | "
                              + " | ".join(str(ended[method, name]) for name in list(OUTCOMES)[1:])
                              + " |\n", report)
        self.assertEqual(set(score), {"rules", SUMMARY, TOOLS, REWORDED})
        self.assertIn(f"rules right 16/16 {SUMMARY} right 0/16, 2 abstained, 14 not run {TOOLS} "
                      f"right 2/16, 14 not run {REWORDED} right 0/16, 16 not run Written in "
                      "reports: development.csv, development.md and development.svg", text)

    def test_the_groups_and_the_checks_add_up(self):
        self.save("first.jsonl")
        _, _, found, report = self.run_main()
        kinds, checks = (self.lines_below(report, title) for title in ("By kind of case",
                                                                       "By check"))
        self.assertEqual(kinds["rules"], ["4/4", "12/12", "5/5", "11/11"])
        self.assertEqual(kinds[TOOLS], ["0/4, 4 not run", "2/12, 10 not run", "0/5, 5 not run",
                                        "2/11, 9 not run"])
        self.assertEqual(checks, {"rules": ["16", "16", "16", "0"], SUMMARY: ["0"] * 4,
                                  TOOLS: ["2", "2", "2", "0"], REWORDED: ["0"] * 4})
        self.assertEqual({row["case"] for row in found.values() if row["needs"] == "counts"},
                         {"C", "E", "G", "P"})
        self.assertEqual({row["case"] for row in found.values() if row["kind"] == "recorded"},
                         {"C", "D", "E", "F", "G"})

    def test_what_ran_now_and_what_was_saved_can_be_told_apart(self):
        self.save("first.jsonl")
        _, _, found, report = self.run_main()
        self.assertEqual([found[method, "A"]["ran"] for method in ("rules", SUMMARY, TOOLS)],
                         ["this run", "2026-12-24", "2026-12-24"])
        self.assertEqual([found[method, "A"]["requests"] for method in ("rules", SUMMARY, TOOLS)],
                         ["0", "1", "2"])
        self.assertEqual({row["ran"] for row in found.values() if row["outcome"] == "not_run"},
                         {""})
        self.assertIn("No request was sent\nto make this report.", report)

    def test_a_fair_comparison_uses_the_same_cases(self):
        self.save("first.jsonl")
        _, _, _, report = self.run_main()
        self.assertIn(f"Left out here, because it never ran: {REWORDED}.\n\nOnly 2 of the 16 cases "
                      "were run by every method: A, B.", report)
        self.assertIn(f"| rules | 2/2 |\n| {SUMMARY} | 0/2, 2 abstained |\n| {TOOLS} | 2/2 |\n\n"
                      f"Right on all of them: rules; {TOOLS}.\nThese cases cannot show which "
                      "one is more accurate.\n", report)

    def test_methods_with_different_scores_are_not_called_equal(self):
        self.save_made_up("first.jsonl", ["A", "I"], "2026-12-01", lambda *evidence: {
            "answer": {"missing": ["number 305", "number 306"]}})
        self.assertNotIn("cannot show which", self.run_main()[-1])

    def test_queries_that_the_right_answer_did_not_need_are_counted(self):
        def looks_at_everything(question, evidence):
            left = [query for query in ("sequence", "errors") if query not in evidence]
            return left[0] if left else {"answer": {}}

        self.save_made_up("first.jsonl", ["A", "C", "M", "O"], "2026-12-01", looks_at_everything)
        report = self.run_main()[-1]
        effort = self.lines_below(report, "What it took")
        self.assertEqual([effort[method][:2] for method in ("rules", SUMMARY, TOOLS)],
                         [["14", "0"], ["0", "0"], ["8", "4"]])
        self.assertIn(f"not needed:\n\n- {TOOLS}: errors for A, C; sequence for C, O\n\n", report)
        self.save("first.jsonl")
        self.assertIn("not needed:\n\nNone.\n\n", self.run_main()[-1])

    def test_a_model_that_was_never_asked_counts_as_not_tested(self):
        code, _, found, report = self.run_main()
        self.assertEqual((code, len(found)), (0, 64))
        self.assertEqual(Counter(row["outcome"] for row in found.values()),
                         {"right": 16, "not_run": 48})
        self.assertIn(f"Left out here, because it never ran: {SUMMARY}; {TOOLS}; {REWORDED}.\n\n"
                      "No case was run by two methods or more, so there is nothing to compare.",
                      report)
        picture = (self.folder / "development.svg").read_text(encoding="utf-8")
        self.assertEqual(picture.count(">not tested<"), 3)
        self.assertIn(f"\n| {TOOLS} | - | - | - | - | - | - | not tested |\n", report)
        self.assertIn(f"\n- {TOOLS}: {', '.join(KEY)}\n", report)

    def test_a_run_can_be_spread_over_several_files(self):
        self.save("first.jsonl")
        whole = self.run_main()[2]
        for name in ("A", "B"):
            self.save("first.jsonl" if name == "A" else "second.jsonl", lambda lines: [
                lines[0] | {"cases": [name]}, *(run for run in lines[1:] if run["case"] == name)])
        self.assertEqual(self.run_main()[2], whole)

    def test_only_the_first_answer_to_a_question_counts(self):
        self.save("first.jsonl")
        self.save("second.jsonl", lambda lines: [lines[0], lines[4]])
        code, text, found, report = self.run_main()
        self.assertEqual((code, found, report), (1, {}, ""))
        self.assertEqual(text, f"No report was written: second.jsonl: {TOOLS} was asked before "
                               "about case B")

    def test_answers_to_other_instructions_are_not_added_up(self):
        self.save("first.jsonl")
        for changed, method in (({"settings": {"system": "Be careful."}}, SUMMARY),
                                ({"tools": []}, TOOLS),
                                ({"tools": {"summary": [], "tools": []}}, TOOLS)):
            self.save("second.jsonl", lambda lines: [lines[0] | {"cases": ["C"]} | changed])
            code, text, *_ = self.run_main()
            self.assertEqual((code, text), (1, "No report was written: second.jsonl: "
                                               f"{method} got other settings or words then"))

    def test_when_everything_ran_the_report_says_so(self):
        names = list(KEY)
        self.save_made_up("first.jsonl", names[:6], "2026-12-01", decide, decide)
        self.save_made_up("second.jsonl", names[6:], "2026-12-02", decide, decide)
        _, text, _, report = self.run_main()
        self.assertIn(f"{SUMMARY} right 0/16, 4 wrong, 12 abstained {TOOLS} right 16/16 "
                      f"{REWORDED} right 16/16 ", text)
        self.assertNotIn("Left out here", report)
        self.assertIn("Every method ran all 16 cases, so this compares them on the same ones.",
                      report)
        self.assertIn("Every method ran every planned case.", report)
        # The cases of the first file took 0 to 5 seconds, those of the second one 0 to 9.
        self.assertEqual(self.lines_below(report, "What it took")[TOOLS][4:],
                         ["3.5", "9.0", "2026-12-01, 2026-12-02"])
        self.assertIn("## Wrong answers and failed runs\n\n- Case C, ", report)

    def test_a_finding_too_many_fails_one_check_only(self):
        def answers(question, evidence):
            action = decide(question, evidence)
            if isinstance(action, dict):
                action["answer"]["stray_bytes"] = ["byte 480"]
            return action

        self.save_made_up("first.jsonl", ["A", "I"], "2026-12-01", answers)
        report = self.run_main()[-1]
        self.assertEqual(self.lines_below(report, "By check")[TOOLS], ["2", "0", "2", "0"])

    def test_one_change_is_compared_case_by_case(self):
        def before(question, evidence):  # Case E has 61 frames, and nothing is wrong with it.
            left = [query for query in ("sequence", "errors") if query not in evidence]
            if left and evidence["summary"]["frames"] != 61:
                return left[0]
            return decide(question, evidence)

        def after(question, evidence):  # Case I has 10 frames.
            return {"answer": {}} if evidence["summary"]["frames"] == 10 else decide(
                question, evidence)

        self.save_made_up("first.jsonl", ["A", "C", "D", "E", "I"], "2026-12-01", before, after)
        self.save_made_up("second.jsonl", ["F"], "2026-12-02", before)  # Only one of the two.
        with patch("report.EXPECTED", {"not needed": 3, "worse": 2}):
            report = self.run_main()[-1]
        self.assertIn("Both versions ran 5 of the 16 cases. Queries that were not needed: 5 with "
                      "the first words, 0 with the new ones.\n", report)
        self.assertEqual(self.lines_below(report, "What one change did"), {
            "sequence": [QUERIES["sequence"]["description"], WORDS["sequence"]["description"]],
            "errors": [QUERIES["errors"]["description"], "Two \\| more."]})
        self.assertIn("\n| Better | 3 | A, C, D |\n| Same | 1 | E |\n| Worse | 1 | I |\n", report)
        self.assertIn("Queries that are not needed: 3. Cases that get\n  worse: 2.\n", report)

    def test_without_the_second_version_there_is_nothing_to_compare(self):
        self.save("first.jsonl")
        self.assertIn("\nNo case was run by both versions, so there is nothing to compare.\n",
                      self.run_main()[-1])

    def test_the_report_counts_the_table_and_nothing_else(self):
        def read(path):
            return [row | {"outcome": "wrong"} for row in read_rows(path) if row["case"] < "C"]

        with patch("report.read_rows", read):
            _, text, _, report = self.run_main()
        self.assertEqual(self.lines_below(report, "Score")["rules"], ["0/2", "2", "0", "0", "0"])
        self.assertEqual(self.lines_below(report, "By kind of case")["rules"],
                         ["-", "0/2, 2 wrong", "-", "0/2, 2 wrong"])
        self.assertIn("rules right 0/2, 2 wrong ", text)

    def test_another_model_gets_its_own_lines(self):
        self.save("first.jsonl")
        self.save("second.jsonl", lambda lines: [lines[0] | {"model": "other"}, *lines[1:]])
        _, _, found, report = self.run_main()
        self.assertEqual(len(found), 96)
        self.assertEqual(self.lines_below(report, "Score")["other, tools version"][0], "2/16")

    def test_a_wrong_answer_and_a_failed_run_are_explained(self):
        def change(lines):
            for line, answer in ((lines[3], {"late": ["arrival 5"], "hardware_fault": ["byte 7"]}),
                                 (lines[4], "no idea")):
                case = SEEN[line["case"]]
                line |= run_case(case, lambda question, evidence, answer=answer: {
                    "answer": answer} if "sequence" in evidence else "sequence")
            return lines

        self.save("first.jsonl", change)
        _, _, found, report = self.run_main()
        self.assertIn(f"\n- Case A, {TOOLS}, wrong: left out repeated: arrival 4; wrong "
                      "hardware_fault: byte 7; never looked at: byte 7. The right answer is late: "
                      "arrival 5; repeated: arrival 4.\n", report)
        self.assertIn(f"\n- Case B, {TOOLS}, failed: bad_answer: ", report)
        self.assertEqual(found[TOOLS, "B"]["answer"], "")
        self.assertEqual(self.lines_below(report, "By check")[TOOLS], ["1", "0", "0", "1"])

    def test_rules_that_break_stay_in_the_total(self):
        def decide(question, observations):
            if observations["summary"]["frames"]:
                raise ZeroDivisionError("oops\nagain")
            return {"answer": {"no_bytes": ["count raw_bytes"]}}

        with patch("rules.decide", decide):
            code, text, found, report = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("rules right 1/16, 1 wrong, 14 failed ", text)
        self.assertEqual(found["rules", "A"]["remarks"], "crashed: ZeroDivisionError: oops again")

    def test_nothing_is_written_if_the_cases_are_not_the_frozen_ones(self):
        for name in ("faults", "changes"):
            with patch(f"report.{name}", return_value=["case A changed"]):
                code, text, found, report = self.run_main()
            self.assertEqual((code, found, report), (1, {}, ""))
            self.assertIn("No report was written: the cases are not the frozen ones.", text)

    def test_a_damaged_file_stops_the_report(self):
        (self.saved / "broken.jsonl").write_text("no JSON", encoding="utf-8")
        code, text, found, report = self.run_main()
        self.assertEqual((code, found, report), (1, {}, ""))
        self.assertIn("No report was written: broken.jsonl", text)
        for change in (lambda run: run.pop("calls"), lambda run: run.update(seconds=None),
                       lambda run: run["calls"][0].pop("dollars")):
            def spoil(lines, change=change):
                change(lines[1])
                return lines

            self.save("broken.jsonl", spoil)
            self.assertEqual(self.run_main()[:2], (1, "No report was written: broken.jsonl is not "
                                                      "a complete file of live.py"))
        rules = (RESULTS / "d09-rules-development.json").read_text(encoding="utf-8")
        (self.saved / "broken.jsonl").write_text(rules, encoding="utf-8")
        self.assertIn("is not a complete file of live.py", self.run_main()[1])

    def test_the_picture_shows_the_numbers_of_the_report(self):
        self.saved = RESULTS
        report = self.run_main(VERSIONS["reworded"])[-1]
        root = ElementTree.parse(self.folder / "development.svg").getroot()
        words = [part.text for part in root.iter("{http://www.w3.org/2000/svg}text")]
        score, effort = (self.lines_below(report, title) for title in ("Score", "What it took"))
        shown = {heading: words[words.index(heading) + 1:][:7]
                 for heading in ("Right answers, of 16", "Queries", "Cost in US dollars")}
        self.assertEqual(shown["Right answers, of 16"][:4],
                         [line[0].split("/")[0] for line in score.values()])
        queries = []
        for made, extra in (line[:2] for line in effort.values()):
            queries += [str(int(made) - int(extra)), extra] if int(extra) else [made]
        self.assertEqual(shown["Queries"][:len(queries)], queries)
        self.assertEqual(shown["Cost in US dollars"][:4], [
            f"{float(line[3]):.2f}" if float(line[3]) else "0" for line in effort.values()])
        self.assertIn("](development.svg)\n", report)

    def test_the_stored_report_is_the_one_that_this_program_writes(self):
        """The time that the rules take differs from run to run, so it is left out here."""
        self.saved = RESULTS
        _, _, _, report = self.run_main(VERSIONS["reworded"])
        self.assertEqual((REPORTS / "development.md").read_text(encoding="utf-8"), report)
        pictures = [(folder / "development.svg").read_text(encoding="utf-8")
                    for folder in (REPORTS, self.folder)]
        self.assertEqual(*pictures)
        stored, new = (read_rows(folder / "development.csv") for folder in (REPORTS, self.folder))
        for row in stored + new:
            row["seconds"] = "" if row["method"] == "rules" else row["seconds"]
        self.assertEqual(stored, new)


if __name__ == "__main__":
    unittest.main()

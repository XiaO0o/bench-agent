"""Checks for the final evaluation. The development cases stand in for the held-out ones.

Nothing here uses a network. The replies of the model come from its saved runs.
"""

import inspect
import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import final
import live
from agent import Stopped, investigate
from dataset import load_cases
from final import changed
from grade import read_saved
from model import QUERIES, RESULTS, VERSIONS, build_request
from report import make_rows, read_rows

HERE = Path(__file__).parents[1]
VERSION, SEEN, KEY = load_cases()
METHODS = ["rules", *(f"claude-opus-5-6, {name} version" for name in VERSIONS)]
GUESS = {"rules": 15, "summary": 5, "tools": 14, "reworded": 16}


class ChangedTests(unittest.TestCase):
    """The checks for changed()."""

    FROZEN = {"rules.py": "9f3a", "grade.py": "07bc", "model.py": "44d1"}

    def test_the_same_files_give_an_empty_list(self):
        self.assertEqual(changed(self.FROZEN, dict(self.FROZEN)), [])
        turned = dict(reversed(self.FROZEN.items()))
        self.assertEqual(changed(self.FROZEN, turned), [], "the order of the files is no change")

    def test_another_hash_is_a_change(self):
        self.assertEqual(changed(self.FROZEN, self.FROZEN | {"grade.py": "07bd"}),
                         ["grade.py changed"])

    def test_a_file_that_is_gone_is_named(self):
        self.assertEqual(changed(self.FROZEN, {"rules.py": "9f3a", "model.py": "44d1"}),
                         ["grade.py is gone"])

    def test_a_file_that_was_not_frozen_is_named(self):
        self.assertEqual(changed(self.FROZEN, self.FROZEN | {"extra.py": "9f3a"}),
                         ["extra.py is new"])

    def test_every_difference_is_listed_the_frozen_files_first(self):
        now = {"new.py": "1111", "model.py": "2222", "rules.py": "3333", "also.py": "4444"}
        self.assertEqual(changed(self.FROZEN, now), [
            "rules.py changed", "grade.py is gone", "model.py changed", "new.py is new",
            "also.py is new"])

    def test_one_side_can_be_empty(self):
        self.assertEqual(changed({}, {"rules.py": "9f3a"}), ["rules.py is new"])
        self.assertEqual(changed({"rules.py": "9f3a"}, {}), ["rules.py is gone"])
        self.assertEqual(changed({}, {}), [])

    def test_both_lists_stay_as_they_are(self):
        frozen, now = dict(self.FROZEN), {"rules.py": "0000", "new.py": "1111"}
        changed(frozen, now)
        self.assertEqual((frozen, now), (self.FROZEN, {"rules.py": "0000", "new.py": "1111"}))


def replay():
    """Return a function that sends nothing. It repeats what the model once replied."""
    known = {}
    for path in RESULTS.glob("*.jsonl"):
        head, records = read_saved(path)
        for record in records:
            offered = head["tools"]
            words = offered if isinstance(offered, list) else offered[record["version"]]
            for call in record["calls"]:
                tools = [tool for tool in words if tool["name"] in call["tools"]]
                known[call["message"], json.dumps(tools)] = call["reply"]
    sent = []

    def send(request):
        sent.append(request)
        return known[request["messages"][0]["content"], json.dumps(request.get("tools", []))]

    return send, sent


class FinalTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.answers, self.frozen = self.folder / "answers", self.folder / "final.json"
        self.reports = self.folder / "reports"
        self.reports.mkdir()
        (self.reports / "development.csv").write_bytes(
            (HERE / "reports" / "development.csv").read_bytes())
        for change in (patch.object(final, "FINAL", self.answers),
                       patch.object(final, "FROZEN", self.frozen),
                       patch.object(final, "REPORTS", self.reports),
                       patch.object(final, "load_cases", lambda side: (VERSION, SEEN, KEY)),
                       patch.dict(final.EXPECTED, GUESS)):
            change.start()
            self.addCleanup(change.stop)

    def run_main(self, *argv, send=None):
        """Return the exit code and the screen. Without send there is no model to ask."""
        def connect():
            if send is None:
                raise ModuleNotFoundError("no package")
            return send, "anthropic 1.2.3"

        with (redirect_stdout(io.StringIO()) as screen, redirect_stderr(screen),
              patch.object(live, "connect", connect)):
            try:
                code = final.main(argv)
            except SystemExit as stop:
                code = stop.code
        return code, screen.getvalue()

    def edit_frozen(self, **files):
        frozen = json.loads(self.frozen.read_text(encoding="utf-8"))
        frozen["files"] |= files
        self.frozen.write_text(json.dumps(frozen), encoding="utf-8")

    def files(self):
        return {path.name: path.read_bytes() for path in self.answers.glob("*")}

    def test_nothing_runs_before_the_freeze(self):
        for argv in ((), ("run",), ("run", "--spend", "2"), ("report",)):
            code, text = self.run_main(*argv)
            self.assertEqual(code, 1, text)
        self.assertEqual((self.files(), list(self.reports.glob("final*"))), ({}, []))
        self.assertIn("nothing is frozen yet", self.run_main()[1])

    def test_the_freeze_needs_an_expectation_for_each_method(self):
        for wrong in (None, -1, 17, "8", 7.5):
            with patch.dict(final.EXPECTED, tools=wrong):
                code, text = self.run_main("freeze")
            self.assertEqual((code, self.frozen.exists()), (1, False))
            self.assertIn("First write into EXPECTED how many of the 16 cases", text)

    def test_the_freeze_holds_every_file_that_decides_the_result(self):
        code, text = self.run_main("freeze")
        self.assertEqual((code, text), (0, "Frozen in final.json: 14 files.\n"))
        code, text = self.run_main()
        self.assertEqual(code, 0, text)
        self.assertIn(": 14 files\n  nothing changed since then\n", text)
        self.assertIn("  rules                              0 of 16\n", text)
        self.edit_frozen(**{"rules.py": "9f3a"})
        code, text = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("Changed since then:\n  rules.py changed\n", text)

    def test_nothing_runs_if_a_file_differs_from_the_frozen_one(self):
        self.run_main("freeze")
        self.edit_frozen(**{"rules.py": "9f3a", "old.py": "07bc"})
        send, sent = replay()
        code, text = self.run_main("run", "--spend", "2", send=send)
        self.assertEqual((code, text), (1, "Nothing was run, because this is not what was frozen:\n"
                                           "  rules.py changed\n  old.py is gone\n"))
        self.assertEqual((sent, self.files()), ([], {}))

    def test_nothing_happens_if_the_cases_cannot_be_rebuilt(self):
        with patch.object(final, "check_dataset", side_effect=ValueError("case A changed")):
            self.assertEqual(self.run_main("freeze"), (1, "Stopped: case A changed\n"))
            self.assertFalse(self.frozen.exists())
        self.run_main("freeze")
        with patch.object(final, "check_dataset", side_effect=ValueError("case A changed")):
            self.assertEqual(self.run_main("run"), (1, "Stopped: case A changed\n"))
        self.assertEqual(self.files(), {})

    def test_before_the_first_answer_everything_can_be_frozen_again(self):
        self.run_main("freeze")
        self.assertIn("Different from the freeze before:\n  nothing\n", self.run_main("freeze")[1])
        self.edit_frozen(**{"rules.py": "9f3a"})
        self.assertEqual(self.run_main("freeze"), (0, (
            "Frozen in final.json: 14 files.\nDifferent from the freeze before:\n"
            "  rules.py changed\n")))
        self.assertEqual(self.run_main("run")[0], 0)
        frozen = self.frozen.read_bytes()
        code, text = self.run_main("freeze")
        self.assertEqual((code, self.frozen.read_bytes()), (1, frozen))
        self.assertIn("There are answers already", text)

    def test_the_rules_alone_need_no_model(self):
        self.run_main("freeze")
        code, text = self.run_main("run")
        self.assertEqual(code, 0, text)
        self.assertEqual(list(self.files()), ["rules.json"])
        started = read_saved(self.answers / "rules.json")[0]["started"]
        self.assertLessEqual(final.load_frozen()["frozen"], started)
        self.assertEqual({row["ran"] for row in read_rows(self.reports / "final.csv")},
                         {started[:10], ""})
        self.assertIn("rules                              right 16/16\n", text)
        self.assertIn("claude-opus-5-6, tools version     right 0/16, 16 not run\n", text)
        report = (self.reports / "final.md").read_text(encoding="utf-8")
        self.assertIn("| rules | 15/16 | 16/16 | 16/16 |\n", report)
        self.assertIn("| claude-opus-5-6, tools version | 14/16 | not tested | 16/16 |\n", report)
        self.assertIn("## Not tested\n\n- claude-opus-5-6, summary version: A, B, C", report)

    def test_only_the_first_answers_of_the_rules_count(self):
        self.run_main("freeze")
        self.run_main("run")
        first = self.files()
        with patch("rules.decide", side_effect=AssertionError("asked again")):
            code, text = self.run_main("run")
        self.assertEqual((code, self.files()), (0, first))
        self.assertIn("The rules have answered before. Only the first answers count.", text)

    def test_every_method_answers_once_and_the_report_counts_it(self):
        self.run_main("freeze")
        send, sent = replay()
        code, text = self.run_main("run", "--spend", "1.5", send=send)
        self.assertEqual((code, len(sent)), (0, 80), text)
        self.assertEqual(sorted(self.files()), ["model-1.jsonl", "rules.json"])
        rows = read_rows(self.reports / "final.csv")
        dollars = sum(float(row["dollars"]) for row in rows)
        self.assertIn(f"Total cost: {dollars:.4f} of 1.50 dollars.", text)
        self.assertEqual([row["method"] for row in rows], [name for name in METHODS for _ in SEEN])
        stored = {(row["method"], row["case"]): row
                  for row in read_rows(HERE / "reports" / "development.csv")}
        for row in rows:
            for name in ("answer", "outcome", "looked_up", "requests"):
                self.assertEqual(row[name], stored[row["method"], row["case"]][name], row)
        report = (self.reports / "final.md").read_text(encoding="utf-8")
        for line in ("| rules | 15/16 | 16/16 | 16/16 |",
                     "| claude-opus-5-6, summary version | 5/16 | 4/16 | 4/16 |",
                     "| Better | 4 | D, F, O, P |", "Changed since then: nothing.",
                     "Every method ran every planned case."):
            self.assertIn(f"\n{line}\n", report)
        self.assertNotIn("{", report)
        picture = (self.reports / "final.svg").read_text(encoding="utf-8")
        self.assertIn("The same 16 held-out cases, answered by each method", picture)

        before, (send, sent) = self.files(), replay()
        code, text = self.run_main("run", "--spend", "2", send=send)
        self.assertEqual((code, sent, self.files()), (0, [], before))
        self.assertIn("The model has answered everything before.", text)

    def test_a_run_that_was_cut_off_goes_on_with_the_money_that_is_left(self):
        self.run_main("freeze")
        code, text = self.run_main("run", "--spend", "2")
        self.assertEqual((code, list(self.files())), (1, ["rules.json"]))
        self.assertIn("Not tested: ModuleNotFoundError: no package", text)
        send, sent = replay()

        def breaks_off(request):
            if len(sent) == 30:
                raise Stopped("no_reply", "the line is dead")
            return send(request)

        code, text = self.run_main("run", "--spend", "2", send=breaks_off)
        self.assertEqual(code, 1)
        self.assertIn("To go on from there, run the same command again.", text)
        self.assertIn("## Not tested\n\n- claude-opus-5-6, ", (
            self.reports / "final.md").read_text(encoding="utf-8"))
        code, text = self.run_main("run", "--spend", "2", send=send)
        self.assertEqual((code, len(sent)), (0, 80), text)
        heads = [read_saved(self.answers / f"model-{number}.jsonl") for number in (1, 2)]
        spent = sum(call["dollars"] for record in heads[0][1] for call in record["calls"])
        self.assertAlmostEqual(heads[1][0]["limit_dollars"], 2 - spent)
        self.assertEqual([row["outcome"] for row in read_rows(self.reports / "final.csv")
                          ].count("not_run"), 0)

    def test_the_report_can_be_written_again_and_names_later_changes(self):
        self.run_main("freeze")
        self.run_main("run")
        first = {path.name: path.read_bytes() for path in self.reports.glob("final*")}
        with patch("rules.decide", side_effect=AssertionError("asked again")):
            code, text = self.run_main("report", "--folder", str(self.folder / "again"))
        self.assertEqual(code, 0, text)
        self.assertEqual({path.name: path.read_bytes()
                          for path in (self.folder / "again").glob("*")}, first)
        self.edit_frozen(**{"report.py": "9f3a", "rules.py": "07bc"})
        self.run_main("report")
        self.assertIn("\nChanged since then: rules.py changed, report.py changed.\n",
                      (self.reports / "final.md").read_text(encoding="utf-8"))

    def test_the_money_that_was_agreed_is_the_limit(self):
        self.run_main("freeze")
        for argv in (("run", "--spend", "2.01"), ("run", "--spend", "0"), ("run", "--spend", "nan"),
                     ("run", "--spend", "-1"), ("report", "--spend", "1"), ("--spend", "1")):
            send, sent = replay()
            code, text = self.run_main(*argv, send=send)
            self.assertEqual((code, sent, self.files()), (2, [], {}), argv)
            self.assertIn("at most 2.00 dollars were agreed", text)

    def test_a_damaged_file_stops_everything(self):
        self.run_main("freeze")
        self.run_main("run")
        for path, text in ((self.answers / "rules.json", "no JSON"), (self.frozen, "[]"),
                           (self.frozen, '{"frozen": 1, "files": {}}')):
            before = path.read_text(encoding="utf-8")
            path.write_text(text, encoding="utf-8")
            for argv in ((), ("run",), ("report",), ("freeze",)):
                code, screen = self.run_main(*argv)
                self.assertEqual(code, 1, screen)
                self.assertRegex(screen, "Stopped: |There are answers already")
            path.write_text(before, encoding="utf-8")

    def test_the_report_states_the_real_limits(self):
        decisions = inspect.signature(investigate).parameters["max_decisions"].default
        self.assertIn(f"at most {decisions} decisions for each case, and {{seconds}} seconds",
                      final.REPORT)


class HeldOutTests(unittest.TestCase):
    """These use the real held-out cases. A failure names a case but shows nothing of it."""

    def loaded(self, names):
        """Import these modules in a new process, and return every file of ours that it loads."""
        code = (f"import sys, {names}\nfrom pathlib import Path\nhere = Path.cwd()\n"
                "print(*{Path(module.__file__).relative_to(here).as_posix()"
                " for module in sys.modules.values() if getattr(module, '__file__', None)"
                " and here in Path(module.__file__).parents})")
        done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True,
                              encoding="utf-8", cwd=HERE / "bench")
        self.assertEqual(done.returncode, 0, done.stderr)
        return {name for name in done.stdout.split() if not name.startswith(".venv/")}

    def test_only_a_run_with_money_loads_what_uses_a_network(self):
        self.assertNotIn("live.py", self.loaded("final"))

    def test_every_file_that_decides_the_result_is_frozen(self):
        loaded = self.loaded("final, live")
        frozen = {name for names in final.FILES.values() for name in names}
        # These build the cases, and dataset.json has the hashes of what they build. lab.py only
        # shows things on the screen.
        builders = {"cases.py", "database.py", "decode.py", "evidence.py", "held_out/__init__.py",
                    "importer.py", "keycheck.py", "lab.py", "manifest.py", "synthetic.py",
                    "sensorbench/__init__.py", "sensorbench/decoder.py", "sensorbench/timing.py"}
        self.assertEqual(loaded - frozen, builders)
        self.assertEqual(frozen - loaded, {"dataset.json", "requirements-live.txt"})

    def test_every_held_out_case_can_be_run_and_reported(self):
        """Another policy stands in for the rules, so this says nothing about them."""
        _, cases, _ = load_cases("held_out")
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
            folder = Path(folder)
            with (patch.object(final, "FINAL", folder / "answers"),
                  patch.object(final, "FROZEN", folder / "final.json"),
                  patch.object(final, "REPORTS", folder),
                  patch.dict(final.EXPECTED, dict.fromkeys(final.EXPECTED, 4)),
                  patch("rules.decide", lambda question, evidence: {"answer": {}})):
                (folder / "development.csv").write_bytes(
                    (HERE / "reports" / "development.csv").read_bytes())
                codes = [final.main(["freeze"]), final.main(["run"]), final.main([])]
                rows = read_rows(folder / "final.csv")
        self.assertEqual(codes, [0, 0, 0])
        self.assertEqual([row["case"] for row in rows if row["method"] == "rules"], list(cases))

    def test_a_part_of_a_recording_counts_as_recorded(self):
        """The first report called case R made up. No development case is such a part."""
        nothing = {"rules": {"can_look_up": True, "records": {}}}
        rows = make_rows(nothing, load_cases("held_out")[2])
        self.assertEqual({row["case"]: row["kind"] for row in rows},
                         dict.fromkeys("QRST", "recorded") | dict.fromkeys("UVWX", "made up"))

    def test_a_request_about_a_held_out_case_holds_only_what_was_agreed(self):
        agreed = {"summary": {"raw_bytes", "frames", "missing_seq", "excluded", "bad_crc",
                              "unparsed_bytes"},
                  "sequence": {"boot", "position", "first", "last"},
                  "errors": {"offset", "size", "after", "reason"}}
        reasons = {"no_header", "bad_header", "bad_crc", "incomplete"}
        for name, case in load_cases("held_out")[1].items():
            evidence = {part: case[part] for part in agreed}
            message = build_request(case["question"], evidence, QUERIES)["messages"][0]["content"]
            sent = json.loads(message)
            self.assertTrue(sent.pop("question") == SEEN["A"]["question"], name)
            self.assertEqual(set(sent), set(agreed), name)
            rows = [("summary", sent["summary"])] + [
                (part, row) for part in ("sequence", "errors") for row in sent[part]]
            self.assertTrue(all(set(row) == agreed[part] for part, row in rows), name)
            self.assertTrue(all(isinstance(value, int) or value in reasons
                                for _, row in rows for value in row.values()), name)

    def test_the_stored_freeze_still_holds(self):
        """Until the evaluation has run, no frozen file may change. Then the report names it."""
        if not final.FROZEN.exists():
            self.skipTest("nothing is frozen yet")
        if (final.FINAL / "rules.json").exists():
            self.skipTest("the evaluation has run")
        self.assertEqual(changed(final.load_frozen()["files"], final.hashes()), [])

    def test_the_stored_report_is_the_one_that_this_program_writes(self):
        if not (final.FINAL / "rules.json").exists():
            self.skipTest("the evaluation has not run yet")
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()):
            self.assertEqual(final.main(["report", "--folder", folder]), 0)
            for name in ("final.csv", "final.md", "final.svg"):
                self.assertTrue((Path(folder) / name).read_bytes()
                                == (final.REPORTS / name).read_bytes(), name)


if __name__ == "__main__":
    unittest.main()

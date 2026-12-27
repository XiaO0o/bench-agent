"""Checks for the one command that rebuilds everything, and for other computers than mine."""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import demo
from demo import run_steps

HERE = Path(__file__).parents[1]
PROGRAMS = HERE / "bench"


class RunStepsTests(unittest.TestCase):
    """The checks for run_steps()."""

    def run_all(self, *answers):
        """Run steps that return or raise these. Give back the results and what was started."""
        started, names = [], ["one", "two", "three", "four"][:len(answers)]

        def step(name, answer):
            def run():
                started.append(name)
                if isinstance(answer, BaseException):
                    raise answer
                return answer
            return name, run

        results = run_steps([step(*pair) for pair in zip(names, answers)])
        return [tuple(result) for result in results], started

    def test_steps_that_return_0_are_ok(self):
        results, started = self.run_all(0, 0, 0)
        self.assertEqual(results, [("one", "ok"), ("two", "ok"), ("three", "ok")])
        self.assertEqual(started, ["one", "two", "three"], "each step runs once, in this order")

    def test_nothing_is_started_after_a_step_that_failed(self):
        results, started = self.run_all(0, 1, 0, 0)
        self.assertEqual(started, ["one", "two"])
        self.assertEqual(results, [("one", "ok"), ("two", "failed"),
                                   ("three", "not run"), ("four", "not run")])

    def test_a_step_that_crashes_has_failed(self):
        for error in (ValueError("bad file"), KeyError("frames"), SystemExit("wrong option")):
            with self.subTest(type(error).__name__):
                results, started = self.run_all(0, error, 0)
                self.assertEqual(started, ["one", "two"])
                self.assertEqual(results, [("one", "ok"), ("two", "failed"), ("three", "not run")])

    def test_only_0_means_that_a_step_worked(self):
        for answer in (2, -1, None, "done"):
            with self.subTest(answer=answer):
                results, started = self.run_all(answer, 0)
                self.assertEqual(results, [("one", "failed"), ("two", "not run")])
                self.assertEqual(started, ["one"])

    def test_the_last_step_can_fail_too(self):
        self.assertEqual(self.run_all(0, 1)[0], [("one", "ok"), ("two", "failed")])

    def test_without_steps_there_are_no_results(self):
        self.assertEqual(run_steps([]), [])


class DemoTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name) / "out"
        elsewhere = patch.object(demo, "OUT", self.out)
        elsewhere.start()
        self.addCleanup(elsewhere.stop)

    def run_demo(self, steps=None):
        """Run the command. steps replaces the real programs. Return the code and the lines."""
        with redirect_stdout(io.StringIO()) as output:
            if steps is None:
                code = demo.main()
            else:
                with patch.object(demo, "plan", lambda: steps):
                    code = demo.main()
        return code, output.getvalue().splitlines()

    def test_one_command_rebuilds_everything(self):
        stored = {file.name: file.read_bytes() for file in demo.report.REPORTS.iterdir()}
        self.out.mkdir()
        for name in demo.MADE:  # A file of an earlier run must neither stay nor stop this one.
            (self.out / name).write_text("old", encoding="utf-8")
        code, lines = self.run_demo()
        self.assertEqual(code, 0, lines)
        self.assertEqual([line.split("  ")[0] for line in lines[:8]], ["ok"] * 8, lines)
        for words in ("runs 23,", "frozen as version", "raw: byte 39744", "16 of 16 answers agree",
                      "16 of 16 planned cases are right", "development.md", "final.md",
                      "the same as in"):
            self.assertTrue(any(words in line for line in lines[:8]), (words, lines))
        # The scores of the final evaluation are the first ones, from before the rules were fixed.
        self.assertIn("from the answers that were saved", lines[9])
        self.assertEqual([" ".join(line.split()) for line in lines[10:14]], [
            "rules right 7/8, 1 wrong", "claude-opus-5-6, summary version right 2/8, 6 abstained",
            "claude-opus-5-6, tools version right 8/8",
            "claude-opus-5-6, reworded version right 8/8"])
        self.assertEqual({file.name for file in self.out.iterdir()}, set(demo.MADE))
        self.assertEqual(set(demo.REPORT_FILES), set(stored), "every stored report is compared")
        self.assertFalse([file.name for file in self.out.iterdir() if file.read_bytes() == b"old"])
        self.assertEqual(stored, {file.name: file.read_bytes()
                                  for file in demo.report.REPORTS.iterdir()})
        log = (self.out / "log.txt").read_text(encoding="utf-8")
        self.assertEqual(log.count("===== "), 8)
        self.assertIn("I     right      yes       yes       yes       sequence\n", log)

    def test_a_failed_step_tells_why_and_the_rest_is_not_run(self):
        def broken():
            print("Checking 24 cases\n\nNot usable as it is:\n  case D changed")
            return 1

        def never():
            raise AssertionError("this step needs the one before it")

        code, lines = self.run_demo([("first", lambda: print("rows: 3\nbye") or 0, "rows"),
                                     ("second", broken, "fine"), ("third", never, "")])
        self.assertEqual(code, 1)
        self.assertEqual(lines, [
            "ok       first     rows: 3", "failed   second", "not run  third", "",
            "What second printed before it failed:", "Checking 24 cases", "",
            "Not usable as it is:", "  case D changed", "",
            "Not everything worked. The log is out/log.txt"])
        log = (self.out / "log.txt").read_text(encoding="utf-8")
        self.assertIn("bye", log)
        self.assertIn("===== third: not run =====", log)

    def test_a_crash_is_reported_with_its_reason(self):
        def crash():
            raise FileNotFoundError("manifest.csv")

        for step, words in ((crash, "FileNotFoundError: manifest.csv"),
                            (lambda: sys.exit("an older version"), "SystemExit: an older version"),
                            (lambda: 1, "nothing")):
            with self.subTest(words):
                code, lines = self.run_demo([("first", step, "")])
                self.assertEqual((code, lines[0]), (1, "failed   first"))
                self.assertEqual(lines[2:4], ["What first printed before it failed:", words])

    def test_a_step_that_got_lost_is_not_a_success(self):
        for results in ([], [("first", "ok")]):
            with patch.object(demo, "run_steps", lambda steps: results):
                code, lines = self.run_demo([("first", lambda: 0, ""), ("second", lambda: 0, "")])
            self.assertEqual(code, 1, lines)

    def test_another_report_than_the_stored_one_is_a_failure(self):
        self.out.mkdir()
        for name in demo.REPORT_FILES:
            shutil.copy(demo.report.REPORTS / name, self.out)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(demo.compare_with_stored(), 0)
        for name in demo.REPORT_FILES:
            with self.subTest(name):
                text = (self.out / name).read_text(encoding="utf-8")
                (self.out / name).write_text(text.replace("8", "9", 1), encoding="utf-8")
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(demo.compare_with_stored(), 1)
                self.assertIn(f": {name}\n", output.getvalue(), "only this one is named")
                (self.out / name).write_text(text, encoding="utf-8")

    def test_a_folder_that_cannot_be_used_is_explained(self):
        self.out.write_text("a file, not a folder", encoding="utf-8")
        code, lines = self.run_demo()
        self.assertEqual((code, len(lines)), (1, 1))
        self.assertIn("Nothing was run", lines[0])

    def test_nothing_that_could_use_a_network_is_loaded(self):
        code = ("import sys, pathlib, demo; demo.OUT = pathlib.Path(sys.argv[1]); demo.main();"
                "print({'live', 'anthropic'} & set(sys.modules))")
        done = subprocess.run([sys.executable, "-B", "-c", code, str(self.out)],
                              capture_output=True, encoding="utf-8", cwd=PROGRAMS)
        self.assertEqual((done.returncode, done.stdout.splitlines()[-1]), (0, "set()"),
                         done.stderr)


class OtherComputersTests(unittest.TestCase):
    def test_an_old_python_is_told_what_is_needed(self):
        code = "import sys; sys.version_info = (3, 9, 6, 'final', 0); import demo"
        done = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True,
                              encoding="utf-8", cwd=PROGRAMS)
        self.assertEqual(done.returncode, 1)
        self.assertIn("This needs Python 3.10 or newer. This is Python 3.9.6", done.stderr)
        self.assertNotIn("Traceback", done.stderr)

    @unittest.skipUnless(shutil.which("git"), "Git is not on this computer")
    def test_git_keeps_the_line_endings_that_the_hashes_need(self):
        settings = {name: value for name, value in os.environ.items() if name[:4] != "GIT_"}
        names = ["bench/cases.json", "bench/evidence.json", "bench/manifest.csv", "bench/rules.py",
                 "bench/held_out/cases.json", "reports/development.md",
                 "bench/samples/results/day7/summary.json", "bench/sensorbench/decoder.py"]
        with tempfile.TemporaryDirectory() as folder:
            def git(*words):
                return subprocess.run(["git", "-C", folder, *words], capture_output=True,
                                      encoding="utf-8", env=settings, check=True).stdout

            git("init", "-q")
            shutil.copy(HERE / ".gitattributes", folder)
            found = [line.split(": ")[1:] for line in
                     git("check-attr", "eol", "text", "--", *names).splitlines()]
            endings = [tuple(dict(found[at:at + 2]).values()) for at in range(0, len(found), 2)]
        self.assertEqual(endings[:6], [("lf", "auto")] * 6)
        self.assertEqual([text for _, text in endings[6:]], ["unset"] * 2,
                         "a copied file stays byte for byte")

    def test_the_pinned_package_is_the_one_that_the_saved_runs_used(self):
        pinned = [line for line in (PROGRAMS / "requirements-live.txt").read_text(
            encoding="utf-8").splitlines() if not line.startswith("#")]
        used = {json.loads(file.read_text(encoding="utf-8").split("\n")[0])["package"]
                for file in demo.report.RESULTS.glob("*.jsonl")}
        self.assertEqual([line.replace("==", " ") for line in pinned], sorted(used))


if __name__ == "__main__":
    unittest.main()

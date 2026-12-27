"""Checks on what Git would publish: nothing private, links that work, a README that is true."""

import ast
import csv
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import cases
import database
import demo
import diagnose
import held_out

HERE = Path(__file__).parents[1]
PROGRAMS = HERE / "bench"
PRIVATE = {
    "a key": r"sk-ant-\w|-----BEGIN [A-Z ]*PRIVATE KEY|\bgh[pousr]_\w{20}|\bAKIA[0-9A-Z]{16}",
    "a mail address": r"[\w.+-]+@[\w-]+\.[a-z]{2,}",
    "the home folder of a person": r"/(Users|home)/\w|\w:\\Users\\\w",
}
# The recordings themselves, local notes and drafts, and everything that a program builds.
STAY_HERE = (r"\.(bin|csv\.gz|db|pem|key)$"
             r"|(^|/)(\.env|CLAUDE\.md|Claude-Start\.txt|private/|out/|\.venv/)")


def private_parts(text):
    """List what this text holds and nobody else should see."""
    return [f"{what}, line {text.count(chr(10), 0, match.start()) + 1}"
            for what, pattern in PRIVATE.items() for match in re.finditer(pattern, text)]


class PublicTests(unittest.TestCase):
    def test_private_parts_are_found(self):
        name = "someone"  # Put together here, so that this file does not hold any of them.
        for part in ("sk-" + "ant-api03-x1", name + "@" + "example.org", "/Users/" + name,
                     "/home/" + name + "/key", "C:\\Users\\" + name, "gh" + "p_" + "a1" * 18):
            with self.subTest(part):
                self.assertEqual(len(private_parts(f"first line\nsee {part} for more")), 1)
                self.assertIn("line 2", private_parts(f"first line\nsee {part} for more")[0])
        self.assertEqual(private_parts("python3 -B demo.py writes /tmp/x at 10:30"), [])

    @unittest.skipUnless(shutil.which("git") and (HERE / ".git").exists(), "not a Git folder")
    def test_no_file_for_git_holds_anything_private(self):
        settings = {name: value for name, value in os.environ.items() if name[:4] != "GIT_"}
        # Files that are not in Git yet, but would be added, count as well.
        names = subprocess.run(
            ["git", "--no-optional-locks", "ls-files", "-z", "-co", "--exclude-standard"],
            capture_output=True, encoding="utf-8", cwd=HERE, env=settings,
            check=True).stdout.split("\0")
        names = [name for name in names if name and (HERE / name).is_file()]
        self.assertIn("tests/test_public.py", names)
        self.assertEqual([name for name in names if re.search(STAY_HERE, name)], [])
        found = {name: private_parts((HERE / name).read_bytes().decode("utf-8", errors="replace"))
                 for name in names}
        self.assertEqual({name: parts for name, parts in found.items() if parts}, {})


def writes_text(call):
    """Tell whether a call in a program writes a text file."""
    name = getattr(call.func, "attr", getattr(call.func, "id", ""))
    return name == "write_text" or name == "open" and any(
        re.fullmatch("[wax]", str(getattr(word, "value", ""))) for word in call.args)


class LineEndingTests(unittest.TestCase):
    def test_files_have_the_same_line_endings_on_every_system(self):
        """Windows ends a line with two characters, unless the program says how a line ends."""
        silent = set()
        for path in PROGRAMS.glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and writes_text(node) and (
                        "newline" not in {word.arg for word in node.keywords}):
                    silent.add(path.name)
        # These have not changed since the final evaluation was frozen. On Windows they write the
        # same content with other line endings, which is no reason to change them.
        self.assertEqual(silent, {"batch.py", "dataset.py", "live.py"})


class LinkTests(unittest.TestCase):
    def test_every_link_leads_to_something_that_is_published(self):
        documents = [HERE / "README.md", PROGRAMS / "samples" / "README.md",
                     *(HERE / "docs").glob("*.md"), *(HERE / "reports").glob("*.md")]
        broken, checked = [], 0
        for document in documents:
            for link in re.findall(r"\]\(([^)\s]+)\)", document.read_text(encoding="utf-8")):
                if link.startswith("https://"):
                    continue
                checked += 1
                name, _, part = link.partition("#")
                target = (document.parent / name).resolve() if name else document
                works = target.exists() and target.is_relative_to(HERE.resolve()) and not (
                    re.search(STAY_HERE, target.relative_to(HERE.resolve()).as_posix()))
                if works and part:
                    works = part in {
                        re.sub(r"[^\w -]", "", line.lstrip("# ").lower()).replace(" ", "-")
                        for line in target.read_text(encoding="utf-8").splitlines()
                        if line.startswith("#")}
                if not works:
                    broken.append(f"{document.name}: {link}")
        self.assertEqual(broken, [])
        self.assertGreater(checked, 50)

    def test_every_program_that_another_one_names_is_there(self):
        absent = {(path.name, name) for path in PROGRAMS.glob("*.py") for name in re.findall(
            r"python3 (?:-B )?(\S+\.py)", path.read_text(encoding="utf-8"))
            if not (HERE / name).is_file()}
        # The first lines of these two name them as seen from their own folder. Neither has
        # changed since the final evaluation was frozen.
        self.assertEqual(absent, {("agent.py", "agent.py"), ("grade.py", "grade.py")})


class ReadmeTests(unittest.TestCase):
    """People believe a README without running anything, so all that it shows has to be true."""

    def setUp(self):
        self.text = (HERE / "README.md").read_text(encoding="utf-8")

    def printed(self, program, *args):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(program(*args), 0)
        return output.getvalue()

    def test_it_shows_what_the_programs_print(self):
        scores, answer = re.findall(r"```text\n(.*?)```", self.text, re.S)
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(demo, "OUT", Path(folder) / "out"):
                self.assertIn(scores, self.printed(demo.main))
        self.assertIn(answer, self.printed(diagnose.main, ["A"]))

    def test_the_cases_of_the_first_picture_differ_only_in_the_order_of_arrival(self):
        seen = json.loads(cases.CASES.read_text(encoding="utf-8"))
        self.assertEqual(seen["A"]["summary"], seen["B"]["summary"])
        for name, numbers in (("A", [42, 43, 45, 45, 44, 46, 47]), ("B", [42, 43, 45, 45, 43, 46, 47])):
            self.assertEqual(numbers, [number for part in seen[name]["sequence"]
                                       for number in range(part["first"], part["last"] + 1)])

    def test_its_numbers_come_from_the_data(self):
        def rows(name):
            with (HERE / name).open(encoding="utf-8", newline="") as file:
                return list(csv.DictReader(file))

        def right(kind):
            found = [row["outcome"] == "right" for row in rows("reports/final.csv")
                     if (row["method"], row["kind"]) == ("rules", kind)]
            return f"{sum(found)} of {len(found)} right"

        captures = {row["run_key"]: row["source_group"] for row in rows("bench/manifest.csv")}
        decoded = json.loads((PROGRAMS / "evidence.json").read_text(encoding="utf-8")).values()
        made_up = [*cases.MADE_UP.values(), *held_out.MADE_UP.values()]
        dollars = sum(float(row["dollars"]) for name in ("development", "final")
                      for row in rows(f"reports/{name}.csv"))

        def scores(label, method):
            old, new = ([row for row in rows(f"reports/{name}.csv") if row["method"] == method]
                        for name in ("development", "final"))
            return (f"| {label} | {sum(row['outcome'] == 'right' for row in old)} "
                    f"| {sum(row['outcome'] == 'right' for row in new)} "
                    f"| {sum(int(row['queries']) for row in new)} "
                    f"| {sum(float(row['dollars']) for row in new):.2f} |")

        for words in (
                scores("Rules", "rules"),
                *(scores(f"Model, {name}", f"claude-opus-5-6, {name} version")
                  for name in ("summary", "tools", "reworded")),
                f"| {len(captures)}, in {len(set(captures.values()))} boots of one B-U585I-IOT02A "
                f"| {len(made_up)}, from {len({name for name, _ in made_up})} templates |",
                f"| Cases to develop with | {len(cases.RECORDED)} | {len(cases.MADE_UP)} |",
                f"| Held-out cases | {len(held_out.RECORDED)} | {len(held_out.MADE_UP)} |",
                f"{sum(run['counts']['missing_seq'] for run in decoded)} skipped numbers",
                f"| Rules on the held-out cases | {right('recorded')} | {right('made up')} |",
                f"All its answers together cost {dollars:.2f} dollars."):
            with self.subTest(words):
                self.assertIn(words, self.text)
        # "The real recordings contain no late, repeated or damaged frame."
        self.assertEqual({part["event"].split(":")[0] for run in decoded
                          for part in run["sequence"]}, {"start", "gap"})
        self.assertEqual({error["reason"] for run in decoded for error in run["errors"]},
                         {"incomplete", "no_header"})

    def test_the_programs_that_it_names_exist(self):
        programs = re.findall(r"python3 -B (\S+\.py)", self.text)
        self.assertGreater(len(programs), 5)
        for program in programs:
            self.assertTrue((HERE / program).is_file(), program)


class DeliveryTests(unittest.TestCase):
    def test_the_way_from_a_score_to_a_byte_is_true(self):
        text = (HERE / "docs" / "delivery.md").read_text(encoding="utf-8")
        with (HERE / "reports" / "final.csv").open(encoding="utf-8", newline="") as file:
            row, = (row for row in csv.DictReader(file)
                    if (row["method"], row["case"]) == ("rules", "R"))
        missing = [*range(1036, 1040), *range(1044, 1048)]
        self.assertEqual((row["outcome"], row["answer"]), (
            "right", "missing: " + ", ".join(f"number {number}" for number in missing)))
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()) as output:
            db = str(Path(folder) / "bench.db")
            self.assertEqual(database.main(["--db", db, "import"]), 0)
            self.assertEqual(diagnose.main(["R", "--db", db]), 0)
        reason, = re.findall(r"Number 1036 is\s+`(.*?)`", text, re.S)
        self.assertIn(f"number 1036: {' '.join(reason.split())}", output.getvalue())

        decoded = json.loads((PROGRAMS / "evidence.json").read_text(encoding="utf-8"))
        found = decoded["day8/stress-b"]
        shown = re.findall(r"^byte (\d+)   ([0-9A-F ]+)   number (\d+)$", text, re.M)
        self.assertEqual(len(shown), 2)
        for offset, start, number in shown:
            start = bytes.fromhex(start)
            self.assertEqual(int.from_bytes(start[10:14], "little"), int(number))
            self.assertIn((int(offset), int.from_bytes(start[6:10], "little"), int(number)), [
                (part["offset"] + 48 * step, part["boot_id"], part["first_seq"] + step)
                for part in found["sequence"][:2]
                for step in range(part["last_seq"] - part["first_seq"] + 1)])


class FreshCopyTests(unittest.TestCase):
    """What the documents tell others to type has to work without anything from this computer."""

    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.copy = Path(folder.name) / "copy"
        shutil.copytree(HERE, cls.copy, ignore=shutil.ignore_patterns(
            ".*", "*.db", "__pycache__", "out", "private", "CLAUDE.md", "Claude-Start.txt"))

    def type_in(self, *words, **more):
        # Windows shows every letter in a window, but not if the output goes to another program.
        return subprocess.run([sys.executable, "-B", *words], cwd=self.copy, encoding="utf-8",
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              env=os.environ | {"PYTHONUTF8": "1"}, **more)

    def test_every_command_in_the_readme_and_the_delivery_page_works(self):
        text = "".join((self.copy / name).read_text(encoding="utf-8")
                       for name in ("README.md", "docs/delivery.md"))
        commands = list(dict.fromkeys(re.findall(r"python3 -B ([^`\n]+)", text)))
        self.assertLessEqual({"-m unittest", "bench/diagnose.py R --db out/bench.db"},
                             set(commands))
        for command in commands:
            if command == "-m unittest":  # It would start this test again.
                continue
            done = self.type_in(*command.split(), input="")
            if "--root" in command:  # The raw files are in the other repository.
                self.assertIn("there is no folder", done.stdout, command)
            else:
                self.assertEqual(done.returncode, 0, f"{command}\n{done.stdout}")

    @unittest.skipIf(os.name == "nt" or not shutil.which("bash"), "one command needs bash")
    def test_every_command_of_the_tour_shows_what_is_said(self):
        text = (self.copy / "docs" / "demo-script.md").read_text(encoding="utf-8")
        self.assertIn("`python3 -B bench/database.py import` once before", text)
        self.assertEqual(self.type_in("bench/database.py", "import").returncode, 0)
        for command, words in zip(re.findall(r"```sh\n(.*?)\n```", text, re.S), (
                ["shows the bytes that prove it"],
                ["arrival 5              number 44", "arrival 5              number 43", "  late:",
                 "  missing:"],
                ["Recorder  finished normally", "no_bytes: Nothing was received"],
                ["rules                              right 7/8", "right 2/8, 6 abst", "right 8/8"],
                ["byte 336         48 bytes", "byte 384         48 bytes", "  damaged:"],
                ["only 8 new cases", "This was no blind test"]), strict=True):
            typed = command.replace("python3 ", f"{shlex.quote(sys.executable)} ")
            shown = subprocess.run(["bash", "-c", typed], cwd=self.copy, encoding="utf-8",
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout
            for part in words:
                self.assertIn(part, shown, command)
            self.assertLessEqual(max(map(len, shown.expandtabs().split("\n"))), 150, command)


if __name__ == "__main__":
    unittest.main()

"""Checks for the paid runs. A stand-in takes the place of the package, so nothing is sent."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agent import Stopped
from batch import SECONDS, compare, run_case
from dataset import load_cases, load_frozen
from live import APPROVED, asked, connect, main
from model import MODEL, QUERIES, RESULTS, VERSIONS, Budget, ask_model, build_request, offer
from tests.test_model import answers, looks_up, says


class AnthropicError(Exception):
    """The names of these errors are those of the package."""


class APITimeoutError(AnthropicError):
    pass


class RateLimitError(AnthropicError):
    pass


def service(*replies):
    """Stand in for the package. It gives these replies and keeps the requests it gets."""
    waiting, package = list(replies), SimpleNamespace(
        __version__="1.2.3", AnthropicError=AnthropicError, APITimeoutError=APITimeoutError,
        sent=[])

    def create(**request):
        package.sent.append(request)
        reply = waiting.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(to_dict=lambda mode: reply, _request_id="req_1")

    def client(**options):
        package.options = options
        return SimpleNamespace(messages=SimpleNamespace(create=create))

    package.Anthropic = client
    return package


TWO = {name: VERSIONS[name] for name in ("summary", "tools")}
# Both versions answer A, then both answer B.
GOOD = [answers(),
        looks_up("sequence"), answers(("late", ["arrival 5"]), ("repeated", ["arrival 4"])),
        answers(),
        looks_up("sequence"), looks_up("errors"), answers(("missing", ["number 44"]))]


class ConnectTests(unittest.TestCase):
    def send(self, reply):
        package = service(reply)
        with patch.dict(sys.modules, anthropic=package):
            send, name = connect()
        return package, name, send

    def test_a_request_is_sent_once_and_ends_before_the_loop_gives_up(self):
        reply = says("end_turn", {"type": "thinking", "thinking": "Why", "signature": "Zm9v"})
        package, name, send = self.send(reply)
        self.assertEqual(name, "anthropic 1.2.3")
        self.assertEqual(package.options["base_url"], "https://api.anthropic.com")
        self.assertEqual(package.options["max_retries"], 0)
        self.assertLess(package.options["timeout"], SECONDS)
        got = send({"model": "any", "max_tokens": 5})
        self.assertEqual(package.sent, [{"model": "any", "max_tokens": 5}])
        self.assertEqual((got["request_id"], got["usage"]), ("req_1", reply["usage"]))
        self.assertEqual(got["content"][-1], {"type": "thinking", "thinking": "Why"})

    def test_an_error_ends_the_run_and_its_text_is_only_shown(self):
        for error, kind, saved, shown in (
                (APITimeoutError("Timed out."), "timeout", "no reply within 50 seconds", ""),
                (RateLimitError("Limit of account 7"), "no_reply", "RateLimitError",
                 "RateLimitError: Limit of account 7\n")):
            with self.subTest(kind=kind), redirect_stdout(io.StringIO()) as screen:
                with self.assertRaises(Stopped) as caught:
                    self.send(error)[2]({})
                self.assertEqual((caught.exception.kind, str(caught.exception)), (kind, saved))
                self.assertEqual(screen.getvalue(), shown)


class LiveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "new" / "first.jsonl"

    def run_main(self, package, *cases, spend="10", save=True, results=None, versions=TWO):
        """Return the exit code and the screen. The new file is in results if nothing is said."""
        argv = [*cases, *(["--spend", spend] if spend else []),
                *(["--save", str(self.file)] if save else [])]
        with redirect_stdout(io.StringIO()) as screen, redirect_stderr(screen), \
                patch.dict(sys.modules, anthropic=package), \
                patch("live.RESULTS", results or self.file.parent), \
                patch.dict("model.VERSIONS", versions, clear=True):
            try:
                code = main(argv)
            except SystemExit as stop:
                code = stop.code
        return code, " ".join(screen.getvalue().split())

    def saved_as(self, name):
        text = self.file.with_name(name).read_text(encoding="utf-8")
        return [json.loads(line) for line in text.splitlines()]

    def saved(self):
        return self.saved_as(self.file.name)

    def test_both_versions_answer_every_case(self):
        code, text = self.run_main(service(*GOOD), "a", "B", "A")
        self.assertEqual(code, 0, text)
        self.assertTrue(text.startswith(
            "A summary abstained counts only the evidence is not enough A tools right sequence "
            "late: arrival 5; repeated: arrival 4 B summary abstained counts only the evidence is "
            "not enough B tools wrong sequence + errors missing: number 44 left out repeated: "
            "arrival 4, arrival 5 summary 0 right, 0 wrong, 2 abstained, 0 failed. Requests: 2. "
            "Cost: 0.0280 dollars. tools 1 right, 1 wrong, 0 abstained, 0 failed. Requests: 5. "
            "Cost: 0.0700 dollars. Total cost: "), text)
        self.assertIn("Total cost: 0.0980 of 10.00 dollars. Saved in", text)
        head, *runs = self.saved()
        self.assertEqual((head["model"], head["package"], head["dataset"], head["limit_dollars"]),
                         (MODEL, "anthropic 1.2.3", 1, 10))
        self.assertEqual([[run["case"], run["version"]] for run in runs],
                         [[case, version] for case in head["cases"]
                          for version in head["versions"]])
        self.assertEqual([[call["tools"] for call in run["calls"]] for run in runs],
                         [[[]], [["sequence", "errors"], ["errors"]],
                          [[]], [["sequence", "errors"], ["errors"], []]])
        self.assertEqual(runs[3]["queries"], ["sequence", "errors"])
        self.assertEqual(runs[3]["differs"], ["left out repeated: arrival 4, arrival 5"])

    def test_the_saved_file_shows_every_request_as_it_was_sent(self):
        package = service(*GOOD)
        self.run_main(package, "A", "B")
        head, *runs = self.saved()
        rebuilt = []
        for version, call in [(run["version"], call) for run in runs for call in run["calls"]]:
            request = {"model": head["model"], **head["settings"],
                       "messages": [{"role": "user", "content": call["message"]}]}
            if call["tools"]:
                request |= {"tools": [tool for tool in head["tools"][version]
                                      if tool["name"] in call["tools"]],
                            "tool_choice": {"type": "auto", "disable_parallel_tool_use": True}}
            rebuilt.append(request)
        self.assertEqual(rebuilt, package.sent)
        replies = [call["reply"] for run in runs for call in run["calls"]]
        self.assertEqual(replies, [reply | {"request_id": "req_1"} for reply in GOOD])

    def test_a_failure_after_a_reply_counts_and_the_run_goes_on(self):
        package = service(answers(), APITimeoutError(), says("max_tokens"),
                          looks_up("sequence"), RateLimitError())
        code, text = self.run_main(package, "A", "B")
        self.assertEqual(code, 0, text)
        self.assertEqual([run["failure"] for run in self.saved()[1:]],
                         [None, "timeout", "no_reply", "no_reply"])
        self.assertIn("A tools failed counts only timeout: no reply within 50 seconds", text)
        self.assertIn("tools 0 right, 0 wrong, 0 abstained, 2 failed. Requests: 3.", text)

    def test_a_case_without_any_reply_stays_open_and_ends_the_run(self):
        code, text = self.run_main(service(*GOOD[:3], RateLimitError("Too many")), "A", "B")
        self.assertEqual(code, 1)
        self.assertIn("Saved in ", text)
        self.assertIn("The run stopped early at case B, summary version: RateLimitError To go on "
                      "from there, use the same command with a new file.", text)
        self.assertEqual([(run["case"], run["version"]) for run in self.saved()[1:]],
                         [("A", "summary"), ("A", "tools")])

    def test_when_the_money_runs_out_nothing_more_is_sent(self):
        package = service(says("end_turn", tokens=(1000, 7000)))
        code, text = self.run_main(package, "A", "B", spend="0.3")
        self.assertEqual((code, len(package.sent)), (1, 1), text)
        self.assertEqual([run["failure"] for run in self.saved()[1:]], ["bad_answer"])
        self.assertIn("Total cost: 0.1440 of 0.30 dollars.", text)
        self.assertIn("The run stopped early at case A, tools version: the next request can cost "
                      "0.18", text)

    def test_the_same_question_is_never_asked_twice(self):
        self.run_main(service(*GOOD[:3], looks_up("sequence"), RateLimitError()), "A", "B")
        self.file = self.file.with_name("second.jsonl")
        first = self.saved_as("first.jsonl")
        self.assertEqual([(run["case"], run["version"]) for run in first[1:]],
                         [("A", "summary"), ("A", "tools"), ("B", "summary")])
        package = service(*GOOD[4:])
        code, text = self.run_main(package, "A", "B")
        self.assertEqual((code, len(package.sent)), (0, 3), text)
        self.assertIn("What has a saved answer is not asked again. B tools ", text)
        head, *runs = self.saved()
        self.assertEqual((head["cases"], head["versions"], len(runs)), (["B"], ["tools"], 1))
        package, self.file = service(*GOOD), self.file.with_name("third.jsonl")
        self.assertEqual(self.run_main(package, "B", "A"), (1, (
            "Nothing was asked. All of this has a saved answer, and only the first counts.")))
        self.assertEqual((package.sent, self.file.exists()), ([], False))

    def test_another_model_is_asked_everything_again(self):
        self.run_main(service(*GOOD), "A", "B")
        first, self.file = self.file, self.file.with_name("second.jsonl")
        head, *runs = self.saved_as("first.jsonl")
        first.write_text("\n".join(map(json.dumps, [head | {"model": "other"}, *runs])),
                         encoding="utf-8")
        package = service(*GOOD)
        self.assertEqual((self.run_main(package, "A", "B")[0], len(package.sent)), (0, 7))

    def test_a_version_with_answers_keeps_its_settings_and_its_words(self):
        """Otherwise nobody could tell which of its answers belong to which words."""
        self.run_main(service(*GOOD), "A", "B")
        self.file = self.file.with_name("second.jsonl")
        head, *runs = self.saved_as("first.jsonl")
        words = offer(sequence="Other words.", errors="More of them.")
        for change, versions, name in (
                ({"settings": {}}, TWO, "summary"), ({}, TWO | {"tools": words}, "tools"),
                ({"tools": {"summary": [], "tools": []}}, TWO, "tools")):
            with self.subTest(change=change, name=name):
                self.file.with_name("first.jsonl").write_text(
                    "\n".join(map(json.dumps, [head | change, *runs])), encoding="utf-8")
                package = service(*GOOD)
                code, text = self.run_main(package, "A", "D", versions=versions)
                self.assertEqual((code, package.sent, self.file.exists()), (1, [], False))
                self.assertIn(f"Not tested: ValueError: first.jsonl has answers of the {name} "
                              "version, which got other settings or words then. Give the new ones "
                              "their own version", text)

    def test_a_version_with_other_words_is_asked_on_its_own(self):
        self.run_main(service(*GOOD), "A", "B")
        self.file = self.file.with_name("second.jsonl")
        words = offer(sequence="Other words.", errors="More of them.")
        package = service(*GOOD[1:3])
        code, text = self.run_main(package, "A", versions=TWO | {"reworded": words})
        self.assertEqual((code, len(package.sent)), (0, 2), text)
        self.assertEqual(package.sent[0]["tools"], list(words.values()))
        head, run = self.saved()
        self.assertEqual((head["versions"], head["tools"], run["version"]),
                         (["reworded"], {"reworded": list(words.values())}, "reworded"))

    def test_versions_that_get_the_same_are_not_asked(self):
        package = service(*GOOD)
        code, text = self.run_main(package, "A", versions=TWO | {"reworded": dict(QUERIES)})
        self.assertEqual((code, package.sent, self.file.exists()), (2, [], False))
        self.assertIn("two versions of the model would get the same", text)

    def test_without_a_first_reply_the_model_counts_as_not_tested(self):
        for error, spend, reason in (
                (RateLimitError("Too many"), "1", "RateLimitError"),
                (APITimeoutError(), "1", "no reply within 50 seconds"),
                (TypeError("no sign-in"), "1", "TypeError: no sign-in"),
                (answers(), "0.01", "the next request can cost 0.18")):
            with self.subTest(reason=reason):
                package = service(error, *GOOD)
                code, text = self.run_main(package, "A", "B", spend=spend)
                self.assertEqual((code, self.file.exists()), (1, False), text)
                self.assertIn(f"Not tested: case A, summary version: {reason}", text)
                self.assertLessEqual(len(package.sent), 1)

    def test_without_the_package_nothing_is_tested(self):
        code, text = self.run_main(None, "A")
        self.assertEqual((code, self.file.exists()), (1, False))
        self.assertIn("Not tested: ModuleNotFoundError: import of anthropic halted", text)

    def test_only_agreed_cases_can_be_sent(self):
        for names, refused in ((["A", "Z"], "Z"), (["1", "b", "day7/sync-a"], "1, DAY7/SYNC-A")):
            package = service(*GOOD)
            code, text = self.run_main(package, *names)
            self.assertEqual((code, package.sent, self.file.exists()), (2, [], False))
            self.assertIn(f"{refused} must not be sent", text)

    def test_no_held_out_case_can_be_sent(self):
        sides = {side: [row["case"] for row in load_frozen()["cases"] if row["split"] == side]
                 for side in ("development", "held_out")}
        self.assertEqual(list(APPROVED), sides["development"])
        for name in sides["held_out"]:
            package = service(*GOOD)
            code, text = self.run_main(package, name)
            self.assertEqual((code, package.sent), (2, []))
            self.assertIn("must not be sent", text)

    def test_a_request_holds_counts_numbers_and_positions_only(self):
        fields = {"summary": {"raw_bytes", "frames", "missing_seq", "excluded", "bad_crc",
                              "unparsed_bytes"},
                  "sequence": {"boot", "position", "first", "last"},
                  "errors": {"offset", "size", "after", "reason"}}
        reasons = {"no_header", "bad_header", "bad_crc", "incomplete"}
        _, seen, _ = load_cases()
        for name in APPROVED:
            evidence = {part: seen[name][part] for part in fields}
            request = build_request(seen[name]["question"], evidence, QUERIES)
            sent = json.loads(request["messages"][0]["content"])
            with self.subTest(case=name):
                self.assertEqual(sent.pop("question"), seen["A"]["question"])
                self.assertEqual(set(sent), set(fields))
                rows = [("summary", sent["summary"])] + [
                    (part, row) for part in ("sequence", "errors") for row in sent[part]]
                for part, row in rows:
                    self.assertEqual(set(row), fields[part])
                    words = {value for value in row.values() if not isinstance(value, int)}
                    self.assertLessEqual(words, reasons)

    def test_a_run_needs_a_limit_and_a_new_file(self):
        for spend in ("0", "-1", "nan", "inf", "one"):
            with self.subTest(spend=spend):
                package = service(*GOOD)
                code, text = self.run_main(package, "A", spend=spend)
                self.assertEqual((code, package.sent), (2, []))
                self.assertIn("argument --spend: invalid", text)
        for missing in ({"spend": None}, {"save": False}):
            package = service(*GOOD)
            self.assertEqual((self.run_main(package, "A", **missing)[0], package.sent), (2, []))

    def test_an_earlier_result_is_never_overwritten(self):
        self.run_main(service(*GOOD), "A")
        earlier = self.file.read_bytes()
        package = service(*GOOD)
        code, text = self.run_main(package, "B")
        self.assertEqual((code, package.sent), (1, []))
        self.assertIn("Not tested: FileExistsError", text)
        self.assertEqual(self.file.read_bytes(), earlier)

    def test_answers_are_only_saved_where_they_are_found_again(self):
        folder = self.file.parent
        for file in (folder / "run.json", folder / "run", folder.parent / "run.jsonl",
                     folder / "more" / "run.jsonl"):
            package = service(*GOOD)
            with self.subTest(file=file):
                self.file = file
                code, text = self.run_main(package, "A", results=folder)
                self.assertEqual((code, package.sent, file.exists()), (2, [], False))
                self.assertIn("save it as new/NAME.jsonl.", text)

    def test_nothing_is_asked_while_an_earlier_result_cannot_be_read(self):
        self.file.parent.mkdir()
        for text in ("no JSON", "{}", "[]", '{"policy": "model", "cases": []}'):
            self.file.with_name("earlier.jsonl").write_text(text, encoding="utf-8")
            package = service(*GOOD)
            self.assertEqual(self.run_main(package, "A"), (1, (
                "Not tested: ValueError: earlier.jsonl does not show what was asked before")))
            self.assertEqual((package.sent, self.file.exists()), ([], False))

    def test_nothing_runs_if_the_cases_are_not_the_frozen_ones(self):
        package = service(*GOOD)
        with patch("live.load_cases", side_effect=ValueError("A is not frozen")):
            self.assertEqual(self.run_main(package, "A"),
                             (1, "Not tested: ValueError: A is not frozen"))
        self.assertEqual(package.sent, [])


class SavedRunTests(unittest.TestCase):
    def test_no_question_that_has_a_saved_answer_is_open(self):
        """The first two files list the queries in another form. They still have to count."""
        first = {(name, version) for name in APPROVED for version in ("summary", "tools")}
        self.assertLessEqual(first, asked(RESULTS))

    def test_every_saved_run_can_be_recomputed_from_its_replies(self):
        """The replies of the real model go through the same program again, without a network."""
        _, seen, key = load_cases()
        saved = [[json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
                 for path in sorted(RESULTS.glob("*.jsonl"))]
        self.assertGreaterEqual(len(saved), 1)
        for head, run in [(head, run) for head, *runs in saved for run in runs]:
            with self.subTest(version=run["version"], case=run["case"]):
                replies = iter([call["reply"] for call in run["calls"]])
                policy, calls = ask_model(lambda request, replies=replies: next(replies),
                                          Budget(1), VERSIONS[run["version"]], head["model"])
                record = run_case(seen[run["case"]], policy)
                self.assertEqual([call["request"]["messages"][0]["content"] for call in calls],
                                 [call["message"] for call in run["calls"]])
                self.assertEqual([call["dollars"] for call in calls],
                                 [call["dollars"] for call in run["calls"]])
                for name in ("status", "queries", "claims", "evidence"):
                    self.assertEqual(record[name], run[name])
                self.assertEqual(compare(record["claims"] or {}, key[run["case"]]["claims"]),
                                 run["differs"])


if __name__ == "__main__":
    unittest.main()

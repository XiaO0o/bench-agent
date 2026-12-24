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
from live import APPROVED, VERSIONS, connect, main
from model import MODEL, Budget, ask_model
from test_model import answers, looks_up, says

FIRST_RUN = Path(__file__).parent / "results" / "d11-opus-ab.jsonl"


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


# The summary version answers A and B, then the tool version does.
GOOD = [answers(), answers(),
        looks_up("sequence"), answers(("late", ["arrival 5"]), ("repeated", ["arrival 4"])),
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

    def run_main(self, package, *cases, spend="10", save=True):
        """Return the exit code and the screen."""
        argv = [*cases, *(["--spend", spend] if spend else []),
                *(["--save", str(self.file)] if save else [])]
        with redirect_stdout(io.StringIO()) as screen, redirect_stderr(screen), \
                patch.dict(sys.modules, anthropic=package):
            try:
                code = main(argv)
            except SystemExit as stop:
                code = stop.code
        return code, " ".join(screen.getvalue().split())

    def saved(self):
        return [json.loads(line) for line in self.file.read_text(encoding="utf-8").splitlines()]

    def test_both_versions_answer_every_case(self):
        code, text = self.run_main(service(*GOOD), "a", "B", "A")
        self.assertEqual(code, 0, text)
        self.assertIn("Version: summary A differs summary only the evidence is not enough", text)
        self.assertIn("Version: tools A right sequence late: arrival 5; repeated: arrival 4", text)
        self.assertIn("0 of 2 answers agree with the key. Failed runs: 0. Requests: 2. "
                      "Cost: 0.0280 dollars.", text)
        self.assertIn("1 of 2 answers agree with the key. Failed runs: 0. Requests: 5. "
                      "Cost: 0.0700 dollars.", text)
        self.assertIn("Total cost: 0.0980 of 10.00 dollars. Saved in", text)
        head, *runs = self.saved()
        self.assertEqual((head["model"], head["package"], head["dataset"], head["limit_dollars"]),
                         (MODEL, "anthropic 1.2.3", 1, 10))
        self.assertEqual([[run["version"], run["case"]] for run in runs],
                         [[version, case] for version in head["versions"]
                          for case in head["cases"]])
        self.assertEqual([[call["tools"] for call in run["calls"]] for run in runs],
                         [[[]], [[]], [["sequence", "errors"], ["errors"]],
                          [["sequence", "errors"], ["errors"], []]])
        self.assertEqual(runs[3]["queries"], ["sequence", "errors"])
        self.assertEqual(runs[3]["differs"], ["left out repeated: arrival 4, arrival 5"])

    def test_the_saved_file_shows_every_request_as_it_was_sent(self):
        package = service(*GOOD)
        self.run_main(package, "A", "B")
        head, *runs = self.saved()
        tools, rebuilt = {tool["name"]: tool for tool in head["tools"]}, []
        for call in [call for run in runs for call in run["calls"]]:
            request = {"model": head["model"], **head["settings"],
                       "messages": [{"role": "user", "content": call["message"]}]}
            if call["tools"]:
                request |= {"tools": [tools[name] for name in call["tools"]],
                            "tool_choice": {"type": "auto", "disable_parallel_tool_use": True}}
            rebuilt.append(request)
        self.assertEqual(rebuilt, package.sent)
        replies = [call["reply"] for run in runs for call in run["calls"]]
        self.assertEqual(replies, [reply | {"request_id": "req_1"} for reply in GOOD])

    def test_a_failure_after_the_first_reply_counts_and_the_run_goes_on(self):
        package = service(answers(), APITimeoutError(), says("max_tokens"), RateLimitError())
        code, text = self.run_main(package, "A", "B")
        self.assertEqual(code, 0, text)
        self.assertEqual([run["failure"] for run in self.saved()[1:]],
                         [None, "timeout", "no_reply", "no_reply"])
        self.assertIn("B failed summary only timeout: no reply within 50 seconds", text)
        self.assertIn("0 of 2 answers agree with the key. Failed runs: 2. Requests: 2.", text)

    def test_when_the_money_runs_out_nothing_more_is_sent(self):
        package = service(says("end_turn", tokens=(1000, 7000)))
        code, text = self.run_main(package, "A", "B", spend="0.3")
        self.assertEqual((code, len(package.sent)), (0, 1), text)
        self.assertEqual([run["failure"] for run in self.saved()[1:]],
                         ["bad_answer", *["over_budget"] * 3])
        self.assertIn("Total cost: 0.1440 of 0.30 dollars.", text)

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
                self.assertIn(f"Not tested: {reason}", text)
                self.assertLessEqual(len(package.sent), 1)

    def test_without_the_package_nothing_is_tested(self):
        code, text = self.run_main(None, "A")
        self.assertEqual((code, self.file.exists()), (1, False))
        self.assertIn("Not tested: ModuleNotFoundError: import of anthropic halted", text)

    def test_only_agreed_cases_can_be_sent(self):
        for names, refused in ((["A", "C"], "C"), (["Z", "b", "D"], "Z, D")):
            package = service(*GOOD)
            code, text = self.run_main(package, *names)
            self.assertEqual((code, package.sent, self.file.exists()), (2, [], False))
            self.assertIn(f"{refused} must not be sent", text)

    def test_the_agreed_cases_hold_no_recorded_data(self):
        kinds = {row["case"]: row["kind"] for row in load_frozen()["cases"]}
        self.assertEqual({kinds[name] for name in APPROVED}, {"synthetic"})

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
        self.file.parent.mkdir()
        self.file.write_text("earlier", encoding="utf-8")
        package = service(*GOOD)
        code, text = self.run_main(package, "A")
        self.assertEqual((code, package.sent), (1, []))
        self.assertIn("Not tested: FileExistsError", text)
        self.assertEqual(self.file.read_text(encoding="utf-8"), "earlier")

    def test_nothing_runs_if_the_cases_are_not_the_frozen_ones(self):
        package = service(*GOOD)
        with patch("live.load_cases", side_effect=ValueError("A is not frozen")):
            self.assertEqual(self.run_main(package, "A"),
                             (1, "Not tested: ValueError: A is not frozen"))
        self.assertEqual(package.sent, [])


class SavedRunTests(unittest.TestCase):
    def test_the_first_run_can_be_recomputed_from_its_replies(self):
        """The replies of the real model go through the same program again, without a network."""
        _, seen, key = load_cases()
        head, *runs = map(json.loads, FIRST_RUN.read_text(encoding="utf-8").splitlines())
        self.assertEqual([(run["version"], run["case"]) for run in runs],
                         [(version, case) for version in VERSIONS for case in APPROVED])
        for run in runs:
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
                self.assertEqual(compare(record["claims"], key[run["case"]]["claims"]),
                                 run["differs"])


if __name__ == "__main__":
    unittest.main()

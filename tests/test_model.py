"""Checks for the model policies. A stand-in replies, so nothing is sent and nothing costs money."""

import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import rules
from agent import FAILURES, Stopped
from answers import load_answers
from batch import run_case
from cases import CASES
from findings import CAUSES, FINDINGS, check_form
from importer import read_object
from model import (ANSWER, EXPECTED, INSTRUCTIONS, PRICES, QUERIES, SETTINGS, SHOWN_BY, VERSIONS,
                   Budget, ask_model, build_request, cost, main, model_view, most, play_back,
                   read_reply, words)

SEEN = read_object(CASES)
COUNTS = {"frames": 19, "missing_seq": 1}
ORDER = [{"boot": 1, "position": 1, "first": 40, "last": 49},
         {"boot": 1, "position": 11, "first": 51, "last": 59}]
ROWS = [{"offset": 480, "size": 48, "after": 10, "reason": "bad_crc"},
        {"offset": 960, "size": 1, "after": 19, "reason": "incomplete"}]


def looked_up(*queries):
    """Return the summary and this evidence. It is new each time, so no test can spoil another."""
    found = {"sequence": [dict(row) for row in ORDER],
             "errors": [row | {"preview": "A5 5A 01 01"} for row in ROWS]}
    return {"summary": dict(COUNTS)} | {name: found[name] for name in queries}


class ModelViewTests(unittest.TestCase):
    """The two versions of a model differ in one thing only: what they can look up."""

    def test_both_versions_start_with_the_same_evidence(self):
        for can_look_up in (False, True):
            with self.subTest(can_look_up=can_look_up):
                self.assertEqual(model_view(looked_up(), can_look_up)[0], {"summary": COUNTS})

    def test_the_order_of_arrival_is_shown(self):
        self.assertEqual(model_view(looked_up("sequence"), True)[0],
                         {"summary": COUNTS, "sequence": ORDER})

    def test_errors_are_shown_without_their_raw_bytes(self):
        self.assertEqual(model_view(looked_up("errors"), True)[0],
                         {"summary": COUNTS, "errors": ROWS})
        self.assertEqual(model_view(looked_up("sequence", "errors"), True)[0],
                         {"summary": COUNTS, "sequence": ORDER, "errors": ROWS})

    def test_only_one_version_can_look_things_up(self):
        self.assertEqual(model_view(looked_up(), False)[1], [])
        self.assertEqual(model_view(looked_up(), True)[1], ["sequence", "errors"])

    def test_each_query_can_be_made_once(self):
        nothing_found = looked_up() | {"sequence": [], "errors": []}
        for observations, expected in (
                (looked_up("sequence"), ["errors"]), (looked_up("errors"), ["sequence"]),
                (looked_up("errors", "sequence"), []), (nothing_found, [])):
            with self.subTest(seen=list(observations)):
                self.assertEqual(model_view(observations, True)[1], expected)

    def test_the_evidence_on_record_stays_as_it_is(self):
        observations = looked_up("sequence", "errors")
        model_view(observations, True)
        self.assertEqual(observations, looked_up("sequence", "errors"))


class RewordedTests(unittest.TestCase):
    """The new words say when each query is worth making. They are the only thing that changes."""

    WORDS = {name: query["description"] for name, query in VERSIONS["reworded"].items()}

    def test_each_query_keeps_its_old_sentence_and_gets_more_words(self):
        """If the old sentence changed too, nobody could tell which change made a difference."""
        for name, text in self.WORDS.items():
            with self.subTest(query=name):
                old = QUERIES[name]["description"]
                self.assertTrue(text.startswith(f"{old} "), f"begin with the old sentence: {old}")

    def test_nothing_else_changes(self):
        old, new = ([query | {"description": ""} for query in queries.values()]
                    for queries in (QUERIES, VERSIONS["reworded"]))
        self.assertEqual(old, new)

    def test_they_are_a_few_whole_sentences_in_english(self):
        for name, text in self.WORDS.items():
            with self.subTest(query=name):
                self.assertTrue(text.isascii(), "use English letters and signs only")
                self.assertRegex(text, r"^[A-Z].*\.$", "start with a capital, end with a full stop")
                self.assertLessEqual(len(text), 250, "every request pays for these words")
                self.assertNotRegex(text, r"[.,;:][A-Za-z]", "a space is missing after a sign")
                self.assertNotRegex(text, r"\s\s", "there are two spaces in a row")

    def test_they_only_name_counts_that_the_model_gets(self):
        for name, text in self.WORDS.items():
            for count in re.findall(r"\w*_\w*", text):
                with self.subTest(query=name):
                    self.assertIn(count, SEEN["A"]["summary"], "the summary has no such count")

    def test_they_are_not_made_for_a_single_case(self):
        for name, text in self.WORDS.items():
            with self.subTest(query=name):
                self.assertLessEqual(set(re.findall(r"\d+", text)), {"0", "1"},
                                     "another number fits only a few cases")
                self.assertNotRegex(text, r"\b[Cc]ase\b", "the model gets no name of a case")

    def test_the_expected_result_is_written_down(self):
        for name, most_possible in (("not needed", 2 * 16), ("worse", 16)):
            with self.subTest(number=name):
                self.assertIn(EXPECTED[name], range(most_possible + 1), "write down a number")


class RequestTests(unittest.TestCase):
    def test_the_versions_differ_in_the_queries_only(self):
        for name, version in ((name, version) for name in SEEN for version in list(VERSIONS)[1:]):
            with self.subTest(case=name, version=version):
                question, start = SEEN[name]["question"], {"summary": SEEN[name]["summary"]}
                alone = build_request(question, start, VERSIONS["summary"])
                able = build_request(question, start, VERSIONS[version])
                tools = able.pop("tools")
                self.assertEqual(tools, list(VERSIONS[version].values()))
                self.assertEqual([tool["name"] for tool in tools], ["sequence", "errors"])
                self.assertTrue(all(tool["strict"] for tool in tools))
                self.assertEqual(able.pop("tool_choice"),
                                 {"type": "auto", "disable_parallel_tool_use": True})
                self.assertEqual(alone, able)

    def test_a_message_holds_the_question_and_the_evidence_and_nothing_else(self):
        for name, case in SEEN.items():
            with self.subTest(case=name):
                request = build_request(case["question"], {
                    query: case[query] for query in ("summary", "sequence", "errors")}, QUERIES)
                self.assertNotIn("tools", request)
                self.assertNotIn("tool_choice", request)
                self.assertEqual(request["system"], INSTRUCTIONS)
                message, = request["messages"]
                rows = [{key: row[key] for key in ("offset", "size", "after", "reason")}
                        for row in case["errors"]]
                self.assertEqual(json.loads(message["content"]), case | {"errors": rows})

    def test_the_instructions_explain_every_name_that_a_model_reads_or_writes(self):
        case, findings = SEEN["M"], FINDINGS | CAUSES
        fields = {*case["summary"], *case["sequence"][0], *case["errors"][0]} - {"preview"}
        explained = re.findall(r"^- ([\w, ]+):", INSTRUCTIONS, re.MULTILINE)
        self.assertEqual({name for names in explained for name in names.split(", ")},
                         fields | set(findings))
        for reason in ("no_header", "bad_header", "bad_crc", "incomplete"):
            self.assertIn(f"{reason} if ", INSTRUCTIONS)
        for name, meaning in findings.items():
            self.assertIn(f"- {name}: {meaning} Places: {SHOWN_BY[name]}.\n", INSTRUCTIONS)
        choices = ANSWER["properties"]["findings"]["items"]["properties"]["finding"]["enum"]
        self.assertEqual(choices, list(findings))

    def test_the_instructions_ask_for_the_places_that_the_answer_key_has(self):
        for name, key in load_answers().items():
            for finding, places in key["claims"].items():
                for kind in {place.split()[0] for place in places}:
                    with self.subTest(case=name, finding=finding, kind=kind):
                        self.assertRegex(SHOWN_BY[finding], rf"\b{kind}s?\b")

    def test_the_rules_need_no_more_than_a_model_gets(self):
        for name, case in SEEN.items():
            with self.subTest(case=name):
                bare = case | {"errors": model_view({"errors": case["errors"]}, True)[0]["errors"]}
                self.assertEqual(run_case(bare, rules.decide)["claims"],
                                 run_case(case, rules.decide)["claims"])


def says(stop_reason, *content, tokens=(1000, 500)):
    """Return a reply in the form of the service."""
    return {"stop_reason": stop_reason, "content": [{"type": "thinking", "thinking": ""}, *content],
            "usage": dict(zip(("input_tokens", "output_tokens"), tokens))}


def looks_up(name):
    return says("tool_use", {"type": "tool_use", "id": "1", "name": name, "input": {}})


def writes(text):
    return says("end_turn", {"type": "text", "text": text})


def answers(*findings):
    return writes(json.dumps({"findings": [{"finding": finding, "places": places}
                                           for finding, places in findings]}))


class ReplyTests(unittest.TestCase):
    def test_a_query_or_an_answer_becomes_an_action(self):
        for reply, action in (
                (looks_up("sequence"), "sequence"),
                (answers(), {"answer": {}}),
                (answers(("late", ["arrival 5"]), ("repeated", ["arrival 4"])),
                 {"answer": {"late": ["arrival 5"], "repeated": ["arrival 4"]}}),
                (answers(("late", ["arrival 5"]), ("Late", ["arrival 8"])),
                 {"answer": {"late": ["arrival 5", "arrival 8"]}})):
            with self.subTest(action=action):
                self.assertEqual(read_reply(reply), action)

    def test_an_unfinished_reply_is_never_used(self):
        for reason in ("max_tokens", "refusal", "schema_enforcement_failed", "tool_use"):
            reply = answers(("late", ["arrival 5"])) | {"stop_reason": reason}
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(Stopped, f"ended with {reason}") as caught:
                    read_reply(reply)
                self.assertEqual(caught.exception.kind, "no_reply")

    def test_a_reply_in_another_form_is_a_bad_answer(self):
        for text in ("Frame 44 is late.", "", "[]", "{}", '{"findings": 5}', '{"findings": [5]}',
                     '{"findings": [{"finding": 5, "places": ["arrival 5"]}]}',
                     '{"findings": [{"finding": "late", "places": "arrival 5"}]}'):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    check_form(read_reply(writes(text))["answer"])
        self.assertEqual(read_reply(says("end_turn")), {"answer": ""})


class CostTests(unittest.TestCase):
    def test_the_price_of_a_request(self):
        self.assertAlmostEqual(cost("claude-opus-5-6", 1_000_000, 0), 4)
        self.assertAlmostEqual(cost("claude-opus-5-6", 0, 1_000_000), 20)
        self.assertAlmostEqual(cost("claude-haiku-5-5", 1000, 500), 0.00035)

    def test_the_most_a_request_can_cost(self):
        request = build_request("Any", looked_up("sequence", "errors"), QUERIES)
        size = sum(len(part.encode()) for part in (
            request["system"], request["messages"][0]["content"], json.dumps(ANSWER)))
        for model in PRICES:  # The service adds some text of its own to each request.
            self.assertGreater(most(request | {"model": model}),
                               cost(model, size + 1000, SETTINGS["max_tokens"]))
        self.assertGreater(most(request | {"system": "é"}), most(request | {"system": "e"}))

    def test_a_budget_is_never_exceeded(self):
        budget, first = Budget(1.0), {"dollars": 0.75}
        budget.add(first)
        with self.assertRaisesRegex(Stopped, "can cost 0.5000 dollars, and 0.2500 are") as caught:
            budget.add({"dollars": 0.5})
        self.assertEqual((caught.exception.kind, budget.spent()), ("over_budget", 0.75))
        first["dollars"] = 0.5
        budget.add({"dollars": 0.5})
        self.assertEqual(budget.spent(), 1.0)


class PolicyTests(unittest.TestCase):
    """The loop runs a model like any other policy."""

    def run_model(self, *replies, queries=QUERIES, limit=10, **settings):
        """Run case A with these replies. Return its record, the calls and the money spent."""
        waiting, budget = list(replies), Budget(limit)

        def send(request):
            reply = waiting.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        policy, calls = ask_model(send, budget, queries, **settings)
        return run_case(SEEN["A"], policy), calls, budget.spent()

    def test_a_model_looks_things_up_and_answers(self):
        replies = looks_up("sequence"), answers(("late", ["arrival 5"]))
        record, calls, spent = self.run_model(*replies)
        self.assertEqual((record["status"], record["queries"], record["claims"]),
                         ("answered", ["sequence"], {"late": ["arrival 5"]}))
        self.assertEqual(record["evidence"], {"arrival 5": "number 44"})
        shown = [json.loads(call["request"]["messages"][0]["content"]) for call in calls]
        self.assertEqual([list(message) for message in shown],
                         [["question", "summary"], ["question", "summary", "sequence"]])
        self.assertEqual([[tool["name"] for tool in call["request"]["tools"]] for call in calls],
                         [["sequence", "errors"], ["errors"]])
        self.assertEqual(tuple(call["reply"] for call in calls), replies)
        self.assertAlmostEqual(spent, 2 * cost("claude-opus-5-6", 1000, 500))
        self.assertTrue(all(call["seconds"] >= 0 for call in calls))

    def test_the_other_version_answers_from_the_summary(self):
        record, calls, _ = self.run_model(answers(), queries={})
        self.assertEqual((record["status"], record["queries"], record["claims"], len(calls)),
                         ("answered", [], {}, 1))
        self.assertNotIn("tools", calls[0]["request"])

    def test_another_model_can_be_asked(self):
        _, (call,), spent = self.run_model(answers(), model="claude-haiku-5-5")
        self.assertEqual((call["request"]["model"], spent),
                         ("claude-haiku-5-5", cost("claude-haiku-5-5", 1000, 500)))

    def test_every_failure_is_recorded(self):
        for reply, failure, error in (
                (says("refusal"), "no_reply", "the reply ended with refusal"),
                (Stopped("no_reply", "the service is busy"), "no_reply", "the service is busy"),
                (Stopped("timeout", "no reply in time"), "timeout", "no reply in time"),
                (looks_up("format"), "unknown_action", "it returned 'format'"),
                (answers(("late", ["frame 44"])), "bad_answer", "it returned {'answer'"),
                (writes("Frame 44 is late."), "bad_answer", "the answer is text"),
                (ConnectionError("no network"), "crashed", "ConnectionError: no network")):
            with self.subTest(error=error):
                record, calls, _ = self.run_model(reply)
                self.assertEqual((record["status"], record["failure"], len(calls)),
                                 ("failed", failure, 1))
                self.assertIn(failure, FAILURES)
                self.assertTrue(record["error"].startswith(error), record["error"])

    def test_a_call_without_a_reply_stays_on_record_and_counts_in_full(self):
        _, (call,), spent = self.run_model(ConnectionError("no network"))
        self.assertEqual((call["reply"], call["seconds"]), (None, None))
        self.assertEqual(spent, most(call["request"]))

    def test_nothing_is_sent_without_enough_money(self):
        record, calls, spent = self.run_model(limit=0.01)  # No reply is waiting for a request.
        self.assertEqual((record["failure"], calls, spent), ("over_budget", [], 0))


class WordsTests(unittest.TestCase):
    def test_everything_but_the_answer_is_put_on_one_line(self):
        thinking = {"type": "thinking", "thinking": "One number\n\nis missing.\n"}
        text = {"type": "text", "text": "I look it up."}
        query = {"type": "tool_use", "name": "sequence", "input": {}}
        for blocks, ending, expected in (
                ([thinking, text, query], "tool_use", "One number is missing. I look it up."),
                ([thinking, text], "end_turn", "One number is missing."),
                ([query], "tool_use", ""), ([text], "end_turn", ""),
                ([thinking], "max_tokens", "One number is missing.")):
            with self.subTest(ending=ending, blocks=len(blocks)):
                self.assertEqual(words({"content": blocks, "stop_reason": ending}), expected)


class PlayBackTests(unittest.TestCase):
    """A saved run ends the way it ended then. Nothing is sent, so it costs nothing."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "run.jsonl"

    def save(self, *replies, **ending):
        """Write a run of case A that got these replies, in the form that live.py uses."""
        case, evidence, calls = SEEN["A"], {"summary": SEEN["A"]["summary"]}, []
        for reply in replies:
            request = build_request(case["question"], evidence, QUERIES)
            calls.append({"message": request["messages"][0]["content"], "reply": reply,
                          "dollars": 0.5})
            evidence["sequence"] = case["sequence"]
        head = {"model": "claude-haiku-5-5", "started": "2027-01-02T03:04:05+00:00"}
        run = {"case": "A", "version": "tools", "seconds": 7.5, "calls": calls} | ending
        self.file.write_text(f"{json.dumps(head)}\n{json.dumps(run)}\n", encoding="utf-8")

    def play(self, case="A"):
        policy, about, seconds, _ = play_back(self.file, "A", "tools")
        self.assertRegex(about, r"^claude-haiku-5-5, tools version, saved on 2027-01-02, "
                                r"requests: (1, dollars: 0\.5|2, dollars: 1\.0)000$")
        self.assertEqual(seconds, 7.5)
        return run_case(SEEN[case], policy)

    def test_the_same_replies_lead_to_the_same_answer(self):
        self.save(looks_up("sequence"), answers(("late", ["arrival 5"])))
        record = self.play()
        self.assertEqual((record["status"], record["queries"], record["claims"]),
                         ("answered", ["sequence"], {"late": ["arrival 5"]}))

    def test_a_run_that_failed_fails_again_at_the_same_step(self):
        for replies, queries, kind, error in (
                ([looks_up("sequence"), None], ["sequence"], "timeout", "no reply in time"),
                ([looks_up("sequence")], ["sequence"], "over_budget", "no money is left"),
                ([says("refusal")], [], "no_reply", "the reply ended with refusal")):
            with self.subTest(kind=kind):
                self.save(*replies, failure=kind, error=error)
                record = self.play()
                self.assertEqual((record["queries"], record["failure"]), (queries, kind))
                self.assertTrue(record["error"].startswith(error))

    def test_a_reply_is_only_used_for_the_evidence_it_belongs_to(self):
        self.save(answers(("late", ["arrival 5"])))
        record = self.play("M")
        self.assertEqual((record["failure"], record["claims"]), ("no_reply", None))
        self.assertIn("the reply in run.jsonl belongs to other evidence", record["error"])

    def test_only_a_run_that_was_saved_can_be_repeated(self):
        self.save(answers())
        for case, version in (("B", "tools"), ("A", "summary")):
            with self.assertRaisesRegex(ValueError, f"no run of {case} by the {version} version"):
                play_back(self.file, case, version)
        head = '{"model": "any", "started": "2027-01-02"}\n'
        for text in ("", "no JSON", "5", "[]\n{}", head + "[5]", head + "{}",
                     head + '{"case": "A", "version": "tools"}',
                     '{\n"policy": "rules",\n"cases": []\n}\n'):
            self.file.write_text(text, encoding="utf-8")
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "is not a file that"):
                play_back(self.file, "A", "tools")


class PrintTests(unittest.TestCase):
    def run_main(self, *argv):
        with redirect_stdout(io.StringIO()) as screen, redirect_stderr(screen):
            try:
                code = main(argv)
            except SystemExit as stop:
                code = stop.code
        return code, screen.getvalue()

    def test_everything_that_would_be_sent_is_shown(self):
        code, text = self.run_main("m")
        self.assertEqual(code, 0)
        case = SEEN["M"]
        for observations in ({"summary": case["summary"]}, {
                query: case[query] for query in ("summary", "sequence", "errors")}):
            request = build_request(case["question"], observations, QUERIES)
            self.assertIn(request["messages"][0]["content"] + "\n", text)
        alone = build_request(case["question"], {"summary": case["summary"]}, {})
        self.assertIn(INSTRUCTIONS, text)
        self.assertIn(json.dumps(ANSWER), text)
        self.assertIn("=== The summary version: queries it can make\nnone\n", text)
        self.assertIn("=== The tools version: queries it can make\n"
                      "sequence: Look up the order in which the frames arrived.\n"
                      "errors: Look up the bytes that belong to no valid record.\n", text)
        self.assertIn("=== The reworded version: queries it can make\n" + "".join(
            f"{name}: {query['description']}\n" for name, query in VERSIONS["reworded"].items()),
                      text)
        self.assertTrue(text.endswith("get for case M. Nothing was sent.\n"))
        full = build_request(case["question"], {
            query: case[query] for query in ("summary", "sequence", "errors")}, {})
        for model in PRICES:  # A case takes three requests at most.
            dearest = max(most(full | {"model": model, "tools": list(queries.values())})
                          for queries in VERSIONS.values())
            self.assertIn(f"{model:<20}{most(alone | {'model': model}):.4f} without queries, "
                          f"{3 * dearest:.4f} with them\n", text)

    def test_a_wrong_name_is_refused(self):
        self.assertEqual(self.run_main("Z")[0], 2)

    def test_nothing_is_shown_if_the_cases_are_not_the_frozen_ones(self):
        with patch("model.load_cases", side_effect=ValueError("A is not frozen")):
            self.assertEqual(self.run_main(), (1, "Nothing was shown: A is not frozen\n"))


if __name__ == "__main__":
    unittest.main()

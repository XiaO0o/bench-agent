"""SensorBench investigation lab. Start with: python3 agent.py A"""

import sys
from copy import deepcopy
from queue import Empty, SimpleQueue
from reprlib import repr as short
from threading import Thread

from findings import check_form
from lab import ask, get_case, review, show

# Every way a run can end without an answer.
FAILURES = {
    "unknown_action": "It returned something that is no action.",
    "repeated_query": "It asked for the same evidence twice.",
    "bad_answer": "It answered, but not with findings and their places.",
    "timeout": "It took too long to decide.",
    "no_answer": "It used up its decisions without an answer.",
    "no_reply": "The model service sent no reply that can be used.",
    "over_budget": "The next request could cost more money than is left.",
    "crashed": "It broke with an error of its own.",
}


class Stopped(Exception):
    """A run that ended without an answer. Its kind is one of FAILURES."""

    def __init__(self, kind, detail):
        super().__init__(detail)
        self.kind = kind


def choose(question, observations):
    """Pick the next tool or return a final answer."""
    summary = observations["summary"]

    if summary["missing_seq"] > 0 and "sequence" not in observations:
        return "sequence"
    return ask(observations)


def refusal(action, observations):
    """Say why an action cannot be carried out, or return None if it can.

    An action is "sequence", "errors" or {"answer": findings}. A policy can return anything
    else by mistake. observations holds the summary and everything that was looked up.

    Return "repeated_query" for evidence that was looked up before, "bad_answer" for an answer
    in the wrong form, and "unknown_action" for anything that is no action at all.
    check_form() raises a ValueError if the findings in an answer have the wrong form.
    """
    if isinstance(action, dict) and set(action) == {"answer"}:
        try:
            check_form(action["answer"])
        except ValueError:
            return "bad_answer"
        return None

    if isinstance(action, str) and action in ("sequence", "errors"):
        if action in observations:
            return "repeated_query"
        return None

    return "unknown_action"


def wait_for(decide, question, observations, seconds):
    """Let a policy decide, but wait no longer than this. None waits as long as it takes.

    A policy that is too late goes on in the background, and nobody listens to it any more.
    """
    if seconds is None:
        return decide(question, observations)
    outcome = SimpleQueue()

    def work():
        try:
            outcome.put((decide(question, observations), None))
        except BaseException as error:  # Hand it over, or the loop would wait for nothing.
            outcome.put((None, error))

    Thread(target=work, daemon=True).start()
    try:
        action, error = outcome.get(timeout=seconds)
    except Empty:
        raise Stopped("timeout", f"it took longer than {seconds} seconds") from None
    if error is not None:
        raise error
    return action


def investigate(case, decide=choose, max_decisions=3, report=show, seconds=None):
    """The same loop can use a human, a Python rule or a model.

    A person answers in words. A rule or a model answers with findings and their places. If
    there is no answer, Stopped says why. `seconds` limits each decision, not the whole run.
    """
    question = case["question"]
    observations = {"summary": case["summary"]}
    report("summary", observations["summary"])

    for _ in range(max_decisions):
        # Hand over a full copy so a policy cannot edit the evidence on record.
        action = wait_for(decide, question, deepcopy(observations), seconds)
        answer = action.get("answer") if isinstance(action, dict) else None
        if isinstance(answer, str) and answer.strip():
            return answer.strip(), observations
        if kind := refusal(action, observations):
            raise Stopped(kind, f"it returned {short(action)}")
        if isinstance(action, dict):
            return answer, observations

        # Each tool reads one field from a local case, only when requested.
        observations[action] = case[action]
        report(action, observations[action])

    raise Stopped("no_answer", f"it used all {max_decisions} decisions")


def practise(case_id):
    """Let a person investigate one case by hand, and show the answer key at the end."""
    case = get_case(case_id)
    print(f"\nBench Agent  /  手动练习 {case_id}\n{case['question']}")
    try:
        answer, trace = investigate(case)
        review(case_id, answer, trace)
    except (EOFError, KeyboardInterrupt):
        print("\n已退出练习。")


if __name__ == "__main__":
    practise(sys.argv[1].upper() if len(sys.argv) > 1 else "A")

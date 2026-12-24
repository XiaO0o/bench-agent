"""Act out every way a run can end, and check that each one stops as it should.

A stand-in takes fixed actions, whatever it sees. This shows that the loop works. It says
nothing about how good a policy is, so these runs never count as results.
"""

import time

from agent import Stopped
from batch import run_case
from dataset import load_cases


def replay(*actions):
    """Return a policy that takes these actions in order, whatever it sees."""
    # Each action but the last one adds one piece of evidence to the summary.
    return lambda question, observations: actions[len(observations) - 1]


def too_slow(question, observations):
    time.sleep(0.5)
    return "sequence"


def broken(question, observations):
    raise ConnectionError("no connection")


def gives_up(kind, detail):
    """Return a policy that stops the run itself, as a model does if it cannot go on."""
    def policy(question, observations):
        raise Stopped(kind, detail)
    return policy


# What the stand-in does, its policy, other limits than usual, and how the run has to end.
DRILLS = [
    ("answers at once", replay({"answer": {}}), {}, "answered"),
    ("looks up everything first",
     replay("errors", "sequence", {"answer": {"late": ["arrival 5"]}}), {}, "answered"),
    ("asks for an unknown tool", replay("format"), {}, "unknown_action"),
    ("returns nothing", replay("sequence", None), {}, "unknown_action"),
    ("asks twice", replay("sequence", "sequence"), {}, "repeated_query"),
    ("answers in words", replay({"answer": "Frame 44 is late."}), {}, "bad_answer"),
    ("makes up a finding", replay({"answer": {"lost": ["number 44"]}}), {}, "bad_answer"),
    ("takes too long", too_slow, {"seconds": 0.05}, "timeout"),
    ("never answers", replay("sequence", "errors"), {"max_decisions": 2}, "no_answer"),
    ("gets no reply", gives_up("no_reply", "the service is busy"), {}, "no_reply"),
    ("runs out of money", gives_up("over_budget", "0.0000 dollars are left"), {}, "over_budget"),
    ("breaks", broken, {}, "crashed"),
]


def main():
    try:
        _, seen, _ = load_cases()
    except (OSError, ValueError) as error:
        print(f"Nothing was run: {error}")
        return 1
    right = 0
    for title, policy, limits, expected in DRILLS:
        record = run_case(seen["A"], policy, **limits)
        ended = record["failure"] or record["status"]
        right += ended == expected
        note = record["error"] or ""
        if ended != expected:
            note = f"should have ended as {expected}. {note}"
        print(f"{title:<27}{' + '.join(record['queries']) or 'summary only':<20}"
              f"{ended:<16}{note}".rstrip())
    print(f"\n{right} of {len(DRILLS)} runs ended as they should. They follow a fixed script, so "
          "they say\nnothing about how good a policy is.")
    return 0 if right == len(DRILLS) else 1


if __name__ == "__main__":
    raise SystemExit(main())

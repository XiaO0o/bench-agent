"""SensorBench investigation lab. Start with: python3 agent.py A"""

import sys
from copy import deepcopy

from lab import ask, get_case, review, show


def choose(question, observations):
    """Pick the next tool or return a final answer."""
    summary = observations["summary"]

    if summary["missing_seq"] > 0 and "sequence" not in observations:
        return "sequence"
    return ask(observations)


def investigate(case, decide=choose, max_decisions=3):
    """The same loop can use a human, a Python rule or a model."""
    question = case["question"]
    observations = {"summary": case["summary"]}
    show("summary", observations["summary"])

    for _ in range(max_decisions):
        # Hand over a full copy so a policy cannot edit the evidence on record.
        action = decide(question, deepcopy(observations))
        if isinstance(action, dict) and set(action) == {"answer"}:
            answer = action["answer"]
            if isinstance(answer, str) and answer.strip():
                return answer.strip(), observations

        if action not in ("sequence", "errors") or action in observations:
            raise ValueError(f"无效或重复的操作 {action!r}")

        # Each tool reads one field from a local case, only when requested.
        observations[action] = case[action]
        show(action, observations[action])

    raise RuntimeError("达到决策次数上限，停止调查。")


if __name__ == "__main__":
    case_id = sys.argv[1].upper() if len(sys.argv) > 1 else "A"
    case = get_case(case_id)
    print(f"\nBench Agent  /  手动练习 {case_id}\n{case['question']}")
    try:
        answer, trace = investigate(case)
        review(case_id, answer, trace)
    except (EOFError, KeyboardInterrupt):
        print("\n已退出练习。")

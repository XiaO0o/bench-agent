"""Terminal interface for practice. No model or serial connection."""

import json
from pathlib import Path

from answers import load_answers, needed_tools
from findings import FINDINGS

DATA = Path(__file__).with_name("cases.json")
TOOLS = {"sequence": "查到达顺序", "errors": "查错误明细"}


def get_case(case_id):
    cases = json.loads(DATA.read_text(encoding="utf-8"))
    if case_id not in cases:
        raise SystemExit(f"请选择 {min(cases)} 到 {max(cases)} 中的一个字母，"
                         "例如 python3 bench/agent.py B")
    return cases[case_id]


def span(first, last):
    return str(first) if first == last else f"{first} to {last}"


def show(name, value):
    print(f"\n[{name}]")
    if name == "summary":
        for key, item in value.items():
            print(f"  {key:<17} {item}")
    elif not value:
        print("  没有记录")
    elif name == "sequence":
        for part in value:
            end = part["position"] + part["last"] - part["first"]
            print(f"  arrival {span(part['position'], end):<17} "
                  f"number {span(part['first'], part['last']):<17} boot {part['boot']}")
    else:
        for part in value:
            print(f"  byte {part['offset']:<20} {part['size']} bytes after arrival "
                  f"{part['after']}, {part['reason']}: {part['preview']}")


def ask(observations):
    choices = {k: label for k, label in TOOLS.items() if k not in observations}
    choices["finish"] = "给出判断"
    print("\n" + "    ".join(f"{key}  {label}" for key, label in choices.items()))
    while True:
        choice = input("下一步 > ").strip().lower()
        if choice == "finish":
            answer = input("写一句判断和依据，或直接回车看标准答案 > ").strip()
            return {"answer": answer or "（跳过作答）"}
        if choice in choices:
            return choice
        print("请输入上方的英文操作名。")


def review(case_id, answer, trace):
    """Compare with the answer key. It is revealed only after the learner stops."""
    key = load_answers()[case_id]
    print("\n调用记录  " + " → ".join([*trace, "finish"]))
    print("你的判断  " + answer)
    if not key["claims"]:
        print("标准答案  还没有写，由你写进 answers.json")
        return
    missing = needed_tools(key).difference(trace)
    if missing:
        print("要核实标准答案中的细节，还需要查 " + "、".join(sorted(missing)))
    for claim, places in key["claims"].items():
        print(f"标准答案  {claim}: {', '.join(places)}\n          {FINDINGS[claim]}")
    print("容易误判  " + key["trap"])
    if case_id == "A":
        print("\n再试 B。先看两次摘要有没有区别，再比较第 5 个到达的序号。")

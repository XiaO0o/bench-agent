"""Terminal interface and reference notes. No model or serial connection."""

import json
from pathlib import Path

DATA = Path(__file__).with_name("cases.json")
TOOLS = {"sequence": "查到达顺序", "errors": "查错误明细"}


def get_case(case_id):
    cases = json.loads(DATA.read_text(encoding="utf-8"))
    if case_id not in cases:
        raise SystemExit("请选择 A、B、C 或 D，例如 python3 agent.py B")
    return cases[case_id]


def show(name, value):
    print(f"\n[{name}]")
    if isinstance(value, dict):
        for key, item in value.items():
            print(f"  {key:<17} {item}")
    elif name == "sequence" and value:
        print("  " + " → ".join(map(str, value)))
    else:
        print("  " + json.dumps(value, ensure_ascii=False))


def ask(observations):
    choices = {k: label for k, label in TOOLS.items() if k not in observations}
    choices["finish"] = "给出判断"
    print("\n" + "    ".join(f"{key}  {label}" for key, label in choices.items()))
    while True:
        choice = input("下一步 > ").strip().lower()
        if choice == "finish":
            answer = input("写一句判断和依据，或直接回车看参考 > ").strip()
            return {"answer": answer or "（跳过作答）"}
        if choice in choices:
            return choice
        print("请输入上方的英文操作名。")


# These notes are revealed only after the learner stops. Keep them out
# of the model's inputs when implementing the automated version.
NOTES = {
    "A": (
        {"sequence"},
        "第 3 个到达的是 45，第 5 个才是 44。44 迟到了，45 重复了。"
        "这段合成回放里 42 到 47 全部出现过。missing_seq 记录跳号事件，迟到后计数仍保留。",
    ),
    "B": (
        {"sequence"},
        "第 5 个到达的是 43。整段合成回放中没有 44，只能说在这个窗口没见到它。"
        "要追查原因还要检查采集边界和发送端计数。",
    ),
    "C": (
        set(),
        "complete=True 只说明采集流程正常结束。接收了 0 字节、0 帧，"
        "无法据此判断链路正常，也无法定位原因。下一步检查发送端是否启动。",
    ),
    "D": (
        {"sequence", "errors"},
        "序号 941 至 1768 连续，共 828 帧。偏移 39744 处只剩 1 字节 A5，"
        "不足以读出下一帧序号或检查 CRC。仅凭这个尾字节无法确认整帧丢失。",
    ),
}


def review(case_id, answer, trace):
    needed, reference = NOTES[case_id]
    print("\n调用记录  " + " → ".join([*trace, "finish"]))
    print("你的判断  " + answer)
    missing = needed.difference(trace)
    if missing:
        print("要核实参考答案中的细节，还需要查 " + "、".join(sorted(missing)))
    print("参考判断  " + reference)
    if case_id == "A":
        print("\n再试 B。先看两次摘要有没有区别，再比较第 5 个到达的序号。")

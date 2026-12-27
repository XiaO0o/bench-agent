"""Let a model answer a case. One version gets only the summary, the others can look things up.

Nothing in this file connects to a network, live.py does that. Run this file with the name of a
case to read everything that a model would get.
"""

import argparse
import json
import time
from pathlib import Path

from agent import Stopped
from dataset import load_cases
from findings import CAUSES, FINDINGS

# US dollars for a million tokens of input and of output, from the price list on 2026-12-24.
PRICES = {
    "claude-opus-5-6": (4.00, 20.00),
    "claude-sonnet-5-6": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
}
MODEL = "claude-opus-5-6"
RESULTS = Path(__file__).with_name("results")  # Every run that live.py has saved.
FINAL = RESULTS / "final"  # The answers to the held-out cases. Only final.py writes them.


def offer(**descriptions):
    """Return queries, each with what a model is told about it.

    A query takes no input, so a model cannot ask for anything else.
    """
    return {name: {"name": name, "description": description, "strict": True, "input_schema": {
        "type": "object", "properties": {}, "additionalProperties": False}}
        for name, description in descriptions.items()}


QUERIES = offer(sequence="Look up the order in which the frames arrived.",
                errors="Look up the bytes that belong to no valid record.")

# The same queries. The model is also told when each one is worth making. Nothing else differs, so
# a comparison shows what these words change.
REWORDED = offer(sequence="Look up the order in which the frames arrived. "
                          "Use this query if frames > 0 and "
                          "(missing_seq > 0 or excluded > 0). Otherwise, skip this query.",
                 errors="Look up the bytes that belong to no valid record. "
                        "Use this query if frames > 0 and "
                        "(bad_crc > 0 or unparsed_bytes > 0). Otherwise, skip this query.")

# What the author of these words expects on the 16 development cases, written down before the model
# is asked: how many queries are not needed (4 with the first words), how many cases get worse.
EXPECTED = {"not needed": 0, "worse": 0}

# What each version of the model can look up.
VERSIONS = {"summary": {}, "tools": QUERIES, "reworded": REWORDED}

# The places that show each finding, as in docs/data-contract.md.
SHOWN_BY = {
    "clean": "the counts frames, missing_seq, excluded, bad_crc and unparsed_bytes",
    "late": "the arrival of that frame",
    "missing": "its number",
    "repeated": "the arrival of each repeat",
    "restarted": "the arrival of its first frame afterwards",
    "no_bytes": "the count raw_bytes",
    "no_frame": "the counts raw_bytes and frames",
    "damaged": "the byte where it starts, and the arrival that skipped its number",
    "cut_off": "the byte where it starts",
    "stray_bytes": "the byte where they start",
    "not_sent": "its number",
    "lost_on_link": "its number",
    "hardware_fault": "every place that shows it",
}
MEANINGS = "\n".join(f"- {name}: {meaning} Places: {SHOWN_BY[name]}."
                     for name, meaning in (FINDINGS | CAUSES).items())

# These are definitions only. How to judge the evidence is up to the model.
INSTRUCTIONS = f"""\
A sensor board sends data frames of 48 bytes over a serial line. It numbers them from 0, and
starts from 0 again after every restart. You get evidence from one recording of that line, in
up to three parts. Answer the question from this evidence only.

"summary" holds counts of the recording.
- raw_bytes: Bytes received. They can include valid records that are no data frames, and data
  frames from outside the measured time.
- frames: Valid data frames, repeats included.
- missing_seq: Numbers that were skipped. A number is skipped when a higher one arrives first,
  whether or not it arrives later.
- excluded: Steps from one frame to the next that are broken by a gap, a repeat, a late frame
  or a restart.
- bad_crc: Frames with a wrong checksum.
- unparsed_bytes: Bytes outside any valid record.

"sequence" lists the frames in the order they arrived. Each row is a stretch of consecutive
numbers from one board boot.
- boot: The board boot, counted from 1.
- position: The place of its first frame in the order of arrival, counted from 1.
- first, last: Its first and last number.

"errors" lists every range of bytes outside any valid record.
- offset, size: Where it starts in the recording, and its length in bytes.
- after: How many frames arrived before it.
- reason: no_header if it does not begin like a frame, bad_header if the header is wrong,
  bad_crc if the checksum is wrong, incomplete if the recording ends before the frame does.

Answer with a list of findings, each with every place that shows it.
{MEANINGS}

Write a place as "arrival 5" for the fifth frame to arrive, "number 44" for a frame number,
"byte 480" for the range of bytes that starts at offset 480, or "count frames" for a count.
Report everything that the evidence shows, and nothing that it does not show. An empty list
says that the evidence is not enough."""

ANSWER = {
    "type": "object",
    "properties": {"findings": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "finding": {"type": "string", "enum": [*FINDINGS, *CAUSES]},
            "places": {"type": "array", "items": {"type": "string"}, "minItems": 1}},
        "required": ["finding", "places"],
        "additionalProperties": False}}},
    "required": ["findings"],
    "additionalProperties": False,
}

# Part of every request, the same for all versions. Defaults differ between models, so all of
# it is written out.
SETTINGS = {
    "max_tokens": 8000,  # The longest reply, including the thinking before it.
    "thinking": {"type": "adaptive", "display": "summarized"},
    "output_config": {"effort": "medium", "format": {"type": "json_schema", "schema": ANSWER}},
    "system": INSTRUCTIONS,
}


def model_view(observations, can_look_up):
    """Return the evidence that a model sees now, and a list of the queries it can still make.

    observations holds the summary and everything that was looked up so far. The model sees all
    of it, except for the "preview" in each row of "errors". Raw bytes must not leave this
    computer. Leave observations themselves as they are.

    can_look_up is False for the version that has to answer from the summary. The other version
    can still make each query that was not made yet, "sequence" or "errors", in this order.
    """
    evidence = observations.copy()
    if "errors" in observations:
        evidence["errors"] = [
            {key: value for key, value in row.items() if key != "preview"}
            for row in observations["errors"]
        ]
    queries = [name for name in QUERIES if name not in observations] if can_look_up else []
    return evidence, queries


def build_request(question, observations, queries, model=MODEL):
    """Return everything that is sent for one decision. queries is what this version can look up.

    Each decision is a new request with all the evidence so far, so a request shows exactly what
    the decision was based on. The versions differ in nothing but the queries.
    """
    evidence, left = model_view(observations, bool(queries))
    message = json.dumps({"question": question} | evidence)
    request = {"model": model} | SETTINGS | {"messages": [{"role": "user", "content": message}]}
    if left:
        request["tools"] = [queries[name] for name in left]
        # The loop carries out one action at a time.
        request["tool_choice"] = {"type": "auto", "disable_parallel_tool_use": True}
    return request


def read_reply(reply):
    """Turn a reply into an action. The loop decides whether it can be carried out."""
    last = {block["type"]: block for block in reply["content"]}
    if reply["stop_reason"] == "tool_use" and "tool_use" in last:
        return last["tool_use"]["name"]
    if reply["stop_reason"] != "end_turn":  # It was cut off, for example, or the model declined.
        raise Stopped("no_reply", f"the reply ended with {reply['stop_reason']}, so it is not used")
    text = last["text"]["text"] if "text" in last else ""
    claims = {}
    try:
        for item in json.loads(text)["findings"]:
            # The service does not promise the case of the letters on every model.
            claims.setdefault(item["finding"].lower(), []).extend(item["places"])
    except (AttributeError, KeyError, TypeError, ValueError):
        return {"answer": text}  # The loop refuses it as a bad answer.
    return {"answer": claims}


def sent(version):
    """Return the settings and the queries that this version gets now."""
    return [SETTINGS, list(VERSIONS[version].values())]


def words(reply):
    """Return what a model wrote before it acted, on one line. Its answer is left out.

    The service sends a summary of the thinking, never all of it, so this is a hint at a reason.
    """
    answered = reply["stop_reason"] == "end_turn"
    parts = [block[block["type"]] for block in reply["content"]
             if block["type"] == "thinking" or block["type"] == "text" and not answered]
    return " ".join(" ".join(parts).split())


def cost(model, tokens_in, tokens_out):
    """Return the price of a request in US dollars."""
    price_in, price_out = PRICES[model]
    return (tokens_in * price_in + tokens_out * price_out) / 1_000_000


def most(request):
    """Return the most a request can cost, before anything is sent.

    A token has at least one byte, so the text cannot have more tokens than bytes. The service
    adds a few hundred tokens of its own for the queries and the form of the answer.
    """
    size = len(json.dumps(request, ensure_ascii=False).encode()) + 2000
    return cost(request["model"], size, request["max_tokens"])


class Budget:
    """The money for one run of this program, in US dollars.

    A call counts with the most it can cost until its reply tells the real price. A call that
    never gets a reply goes on counting in full, so the limit always holds.
    """

    def __init__(self, limit):
        self.limit, self.calls = limit, []

    def spent(self):
        return sum(call["dollars"] for call in self.calls)

    def add(self, call):
        left = self.limit - self.spent()
        if call["dollars"] > left:
            raise Stopped("over_budget", f"the next request can cost {call['dollars']:.4f} "
                                         f"dollars, and {left:.4f} are left")
        self.calls.append(call)


def ask_model(send, budget, queries, model=MODEL):
    """Return a policy that asks a model, and the list in which it keeps its calls.

    send takes a request and returns the reply. Make a new policy for each case. A reply that
    comes too late then stays with the case it belongs to.
    """
    calls = []

    def decide(question, observations):
        request = build_request(question, observations, queries, model)
        call = {"request": request, "reply": None, "dollars": most(request), "seconds": None}
        budget.add(call)
        calls.append(call)
        start = time.perf_counter()
        call["reply"] = reply = send(request)
        call["seconds"] = round(time.perf_counter() - start, 3)
        call["dollars"] = cost(model, reply["usage"]["input_tokens"],
                               reply["usage"]["output_tokens"])
        return read_reply(reply)

    return decide, calls


def find_saved(folder, name, version):
    """Return the file that holds the run of this case by this version of the model."""
    for path in sorted(folder.glob("*.jsonl")):
        try:
            _, *runs = map(json.loads, path.read_text(encoding="utf-8").splitlines())
            if any((run["case"], run["version"]) == (name, version) for run in runs):
                return path
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"{path.name} is not a file that live.py saved") from None
    raise ValueError(f"no saved run holds an answer to {name} by the {version} version")


def play_back(path, name, version):
    """Return a policy that repeats a saved run for free, a line about it, its seconds and calls.

    The replies come from the file, and the program does everything else again. The list of calls
    fills up while the policy runs. Raise ValueError if the file holds no run of this case by
    this version.
    """
    file = Path(path)
    try:
        head, *runs = map(json.loads, file.read_text(encoding="utf-8").splitlines())
        saved = {(run["case"], run["version"]): run for run in runs}.get((name, version))
        calls, seconds = (saved["calls"], saved["seconds"]) if saved else ([], None)
        about = (f"{head['model']}, {version} version, saved on {head['started'][:10]}, requests: "
                 f"{len(calls)}, dollars: {sum(call['dollars'] for call in calls):.4f}")
    except (KeyError, TypeError, ValueError):
        raise ValueError(f"{file.name} is not a file that live.py saved") from None
    if saved is None:
        raise ValueError(f"{file.name} holds no run of {name} by the {version} version")
    waiting = iter(calls)

    def send(request):
        call = next(waiting, None)
        if call and call["message"] != request["messages"][0]["content"]:
            raise Stopped("no_reply", f"the reply in {file.name} belongs to other evidence")
        if not call or call["reply"] is None:  # The run ended here, so it ends here again.
            raise Stopped(saved["failure"], saved["error"])
        return call["reply"]

    policy, repeated = ask_model(send, Budget(float("inf")), VERSIONS[version])
    return policy, about, seconds, repeated


def main(argv=None):
    cli = argparse.ArgumentParser(description="Print what a model would get. Nothing is sent.")
    cli.add_argument("case", nargs="?", default="A", help="a development case, A by default")
    name = cli.parse_args(argv).case.upper()
    try:
        _, seen, _ = load_cases()
    except (OSError, ValueError) as error:
        print(f"Nothing was shown: {error}")
        return 1
    if name not in seen:
        cli.error(f"there is no development case {name}")

    case = seen[name]
    question, start = case["question"], {"summary": case["summary"]}
    everything = start | {query: case[query] for query in QUERIES}
    alone, last = (build_request(question, *step) for step in ((start, {}), (everything, QUERIES)))
    longest = last | {"tools": max(([*queries.values()] for queries in VERSIONS.values()),
                                   key=lambda tools: len(json.dumps(tools)))}
    for title, text in (
            ("Every version: instructions", alone["system"]),
            ("Every version: first message", alone["messages"][0]["content"]),
            ("Every version: form of the answer",
             json.dumps(alone["output_config"]["format"]["schema"])),
            *((f"The {version} version: queries it can make", "\n".join(
                f"{query['name']}: {query['description']}" for query in queries.values())
               or "none") for version, queries in VERSIONS.items()),
            ("After both queries: message", last["messages"][0]["content"]),
            ("Settings", json.dumps({key: alone[key] for key in ("model", "max_tokens", "thinking")}
                                    | {"effort": alone["output_config"]["effort"]})),
            ("The most this case can cost, in US dollars", "\n".join(
                f"{model:<20}{most(alone | {'model': model}):.4f} without queries, "
                f"{3 * most(longest | {'model': model}):.4f} with them" for model in PRICES))):
        print(f"\n=== {title}\n{text}")
    print(f"\nThis is all a model would get for case {name}. Nothing was sent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

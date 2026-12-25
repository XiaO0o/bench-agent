"""Ask a real model to answer cases. Only this file uses a network, and every run costs money.

Run model.py first to read everything that would be sent.
"""

import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from agent import Stopped
from batch import SECONDS, compare, run_case
from dataset import load_cases
from findings import write_out
from grade import OUTCOMES, grade, read_saved
from model import MODEL, QUERIES, RESULTS, SETTINGS, VERSIONS, Budget, ask_model

SERVICE = "https://api.anthropic.com"  # Nothing is sent to any other address.
# The development cases. Of the recorded ones, C to G, only counts, sequence numbers and byte
# positions are sent. The held-out cases must stay here until the final evaluation.
APPROVED = tuple("ABCDEFGHIJKLMNOP")


def connect(seconds=SECONDS - 10):
    """Return a function that sends a request and returns the reply, and the package it uses.

    It gives up before the loop does, so no request is left running. It never sends a request
    twice, because each one can cost money.
    """
    import anthropic  # Only a real run needs this package.

    client = anthropic.Anthropic(base_url=SERVICE, timeout=seconds, max_retries=0)

    def send(request):
        try:
            message = client.messages.create(**request)
        except anthropic.APITimeoutError:
            raise Stopped("timeout", f"no reply within {seconds} seconds") from None
        except anthropic.AnthropicError as error:
            # Its text can name the account, so it is shown here but never saved.
            print(f"{type(error).__name__}: {error}")
            raise Stopped("no_reply", type(error).__name__) from None
        reply = message.to_dict(mode="json") | {"request_id": message._request_id}
        for block in reply["content"]:
            block.pop("signature", None)  # Long, and of no use outside the service.
        return reply

    return send, f"anthropic {anthropic.__version__}"


def trace(call):
    """Keep what a call sent beyond the settings, and everything that came back."""
    request = call["request"]
    return {"message": request["messages"][0]["content"],
            "tools": [tool["name"] for tool in request.get("tools", [])],
            "reply": call["reply"], "dollars": call["dollars"], "seconds": call["seconds"]}


def asked(folder):
    """Return the cases with a saved record, each with the version of the model that ran it.

    None of them is asked again, because only the first answer counts. With another model, other
    settings or other queries it is a new question.
    """
    now, found = [MODEL, SETTINGS, list(QUERIES.values())], set()
    for path in sorted(folder.glob("*.jsonl")):
        try:
            head, records = read_saved(path)
            if [head["model"], head["settings"], head["tools"]] == now:
                found |= {(record["case"], record["version"]) for record in records}
        except (KeyError, TypeError, ValueError):
            raise ValueError(f"{path.name} does not show what was asked before") from None
    return found


def run_cases(todo, seen, key, send, budget, keep):
    """Let the model answer one case after the other. keep takes each record at once.

    todo lists cases, each with a version of the model. Return why the run ended early, or None.
    A case without any reply was not asked: there is no sign-in, no network or no money. That
    says nothing about the model, so the case stays open and the run ends there. A reply that
    takes too long does count, if the service has replied before.
    """
    for name, version in todo:
        policy, calls = ask_model(send, budget, VERSIONS[version])
        record = run_case(seen[name], policy)
        replied, before = (any(call["reply"] for call in some) for some in (calls, budget.calls))
        if not replied and not (before and record["failure"] == "timeout"):
            return f"case {name}, {version} version: {record['error']}"
        record = {"case": name, "version": version} | record | {
            "differs": compare(record["claims"] or {}, key[name]["claims"]),
            "calls": [trace(call) for call in calls]}
        keep(record)
        result = grade(record, key[name], VERSIONS[version])
        print(f"{name}  {version:<9}{result['outcome']:<11}"
              f"{' + '.join(record['queries']) or 'counts only':<19}"
              + ("" if record["claims"] is None else write_out(record["claims"])),
              *(f"{'':<42}{remark}" for remark in result["remarks"]), sep="\n")
    return None


def show_totals(records, key):
    print()
    for version, can_look_up in VERSIONS.items():
        if mine := [record for record in records if record["version"] == version]:
            ended = Counter(grade(record, key[record["case"]], can_look_up)["outcome"]
                            for record in mine)
            counts = ", ".join(f"{ended[name]} {name}" for name in OUTCOMES if name != "not_run")
            calls = [call for record in mine for call in record["calls"]]
            print(f"{version:<9}{counts}. Requests: {len(calls)}. "
                  f"Cost: {sum(call['dollars'] for call in calls):.4f} dollars.")


def amount(text):
    dollars = float(text)
    if not 0 < dollars < float("inf"):
        raise ValueError
    return dollars


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    cli.add_argument("cases", nargs="+", metavar="CASE", help="cases to send, such as A B")
    cli.add_argument("--spend", type=amount, required=True, metavar="DOLLARS",
                     help="the most this run can cost. It stops before it would cost more")
    cli.add_argument("--save", type=Path, required=True, metavar="FILE",
                     help="a new file for the requests, the replies and the answers, such as "
                          "results/my-run.jsonl")
    args = cli.parse_args(argv)
    names = list(dict.fromkeys(name.upper() for name in args.cases))
    if refused := [name for name in names if name not in APPROVED]:
        cli.error(f"{', '.join(refused)} must not be sent. Only {', '.join(APPROVED)} may leave "
                  "this computer")
    if args.save.suffix != ".jsonl" or args.save.resolve().parent != RESULTS.resolve():
        cli.error(f"save it as {RESULTS.name}/NAME.jsonl. Nothing looks for answers elsewhere, so "
                  "the same cases could be asked again")
    try:
        dataset, seen, key = load_cases()
        done = asked(RESULTS)
        todo = [(name, version) for name in names for version in VERSIONS
                if (name, version) not in done]
        if not todo:
            print("Nothing was asked. All of this has a saved answer, and only the first counts.")
            return 1
        send, package = connect()
        args.save.parent.mkdir(parents=True, exist_ok=True)
        file = args.save.open("x", encoding="utf-8")  # Never write over an earlier result.
    except Exception as error:  # Whatever is missing, nothing was sent so far.
        print(f"Not tested: {type(error).__name__}: {error}")
        return 1

    budget, lines = Budget(args.spend), []

    def keep(line):
        """Write each line at once. A reply that cost money must not get lost."""
        lines.append(line)
        file.write(json.dumps(line) + "\n")
        file.flush()

    if len(todo) < len(names) * len(VERSIONS):
        print("What has a saved answer is not asked again.")
    with file:
        keep({"policy": "model", "model": MODEL, "settings": SETTINGS,
              "tools": list(QUERIES.values()), "package": package,
              "started": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "dataset": dataset, "cases": list(dict.fromkeys(name for name, _ in todo)),
              "versions": [name for name in VERSIONS if name in {version for _, version in todo}],
              "limit_dollars": args.spend})
        reason = run_cases(todo, seen, key, send, budget, keep)
    if not lines[1:]:
        args.save.unlink()
        print(f"Not tested: {reason}")
        return 1
    show_totals(lines[1:], key)
    print(f"\nTotal cost: {budget.spent():.4f} of {args.spend:.2f} dollars. Saved in {args.save}")
    if reason:
        print(f"The run stopped early at {reason}\nTo go on from there, use the same command with "
              "a new file.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Ask a real model to answer cases. Only this file uses a network, and every run costs money.

Run model.py first to read everything that would be sent.
"""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from agent import Stopped
from batch import SECONDS, compare, describe, run_case
from dataset import load_cases
from model import MODEL, QUERIES, SETTINGS, Budget, ask_model

SERVICE = "https://api.anthropic.com"  # Nothing is sent to any other address.
APPROVED = ("A", "B")  # Made-up cases. Recorded data needs a new agreement before it is sent.
VERSIONS = {"summary": False, "tools": True}  # Can this version of the model look things up?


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


def run_versions(names, seen, key, send, budget, keep):
    """Let both versions answer each case. keep takes each record as soon as it is there.

    Return why the model was not tested, or None. Without any reply so far there is no sign-in,
    no network or no credit. That says nothing about the model, so the run ends there.
    """
    for version, can_look_up in VERSIONS.items():
        print(f"\nVersion: {version}")
        right = failed = 0
        already, before = len(budget.calls), budget.spent()
        for name in names:
            policy, calls = ask_model(send, budget, can_look_up)
            record = run_case(seen[name], policy)
            if not any(call["reply"] for call in budget.calls):
                return record["error"]
            differs = compare(record["claims"] or {}, key[name]["claims"])
            record = {"case": name, "version": version} | record | {
                "differs": differs, "calls": [trace(call) for call in calls]}
            keep(record)
            print(*describe(record), sep="\n")
            right += not differs
            failed += record["status"] == "failed"
        print(f"{right} of {len(names)} answers agree with the key. Failed runs: {failed}. "
              f"Requests: {len(budget.calls) - already}. "
              f"Cost: {budget.spent() - before:.4f} dollars.")
    return None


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
                     help="a new file for the requests, the replies and the answers")
    args = cli.parse_args(argv)
    names = list(dict.fromkeys(name.upper() for name in args.cases))
    if refused := [name for name in names if name not in APPROVED]:
        cli.error(f"{', '.join(refused)} must not be sent. Only {', '.join(APPROVED)} may leave "
                  "this computer")
    try:
        dataset, seen, key = load_cases()
        send, package = connect()
        args.save.parent.mkdir(parents=True, exist_ok=True)
        file = args.save.open("x", encoding="utf-8")  # Never write over an earlier result.
    except Exception as error:  # Whatever is missing, nothing was sent so far.
        print(f"Not tested: {type(error).__name__}: {error}")
        return 1

    budget = Budget(args.spend)

    def keep(line):
        """Write each line at once. A reply that cost money must not get lost."""
        file.write(json.dumps(line) + "\n")
        file.flush()

    with file:
        keep({"policy": "model", "model": MODEL, "settings": SETTINGS,
              "tools": list(QUERIES.values()), "package": package,
              "started": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "dataset": dataset, "cases": names, "versions": list(VERSIONS),
              "limit_dollars": args.spend})
        reason = run_versions(names, seen, key, send, budget, keep)
    if reason:
        args.save.unlink()
        print(f"Not tested: {reason}")
        return 1
    print(f"\nTotal cost: {budget.spent():.4f} of {args.spend:.2f} dollars. Saved in {args.save}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

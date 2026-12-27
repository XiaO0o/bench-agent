"""Let the rules answer the development cases, and compare each answer with the key."""

import argparse
import hashlib
import json
import time
from pathlib import Path

import rules
from agent import Stopped, investigate
from dataset import load_cases
from findings import LIMITS, seen_at, write_out
from lab import show

SECONDS = 60  # The time a policy gets for each decision.


def quiet(name, value):
    """Take a piece of evidence and show nothing."""


def run_case(case, decide, report=quiet, seconds=SECONDS, **limits):
    """Return what a policy did with one case. A run that fails is recorded, not raised."""
    record = {"status": "failed", "failure": None, "error": None, "queries": [], "claims": None,
              "evidence": {}, "limits": [], "seconds": None}

    def note(name, value):
        if name != "summary":
            record["queries"].append(name)
        report(name, value)

    start = time.perf_counter()
    try:
        claims, seen = investigate(case, decide, report=note, seconds=seconds, **limits)
        if isinstance(claims, str):
            raise Stopped("bad_answer", "the answer is text and names no findings")
    except Stopped as stop:
        record |= {"failure": stop.kind, "error": str(stop)}
    except (Exception, SystemExit) as error:  # One bad run must not stop the others.
        record |= {"failure": "crashed", "error": f"{type(error).__name__}: {error}"}
    else:
        record |= {
            "status": "answered", "claims": claims, "evidence": seen_at(claims, seen),
            "limits": [LIMITS[finding] for finding in claims if finding in LIMITS]}
    record["seconds"] = round(time.perf_counter() - start, 6)
    return record


def compare(claims, key):
    """List what an answer leaves out, and what it says without being right."""
    found = []
    for word, one, other in (("left out", key, claims), ("wrong", claims, key)):
        for finding, places in one.items():
            rest = [place for place in places if place not in other.get(finding, [])]
            if rest:
                found.append(f"{word} {finding}: {', '.join(rest)}")
    return found


def run_rules(cases, key, report=quiet):
    """Let the rules answer one case after the other, and add how each answer differs."""
    for name, case in cases.items():
        record = run_case(case, rules.decide, report)
        differs = compare(record["claims"] or {}, key[name]["claims"])
        yield {"case": name} | record | {"differs": differs}


def describe(record):
    """Return the lines that sum up one record: queries and answer, then each difference."""
    if record["status"] == "failed":
        mark, answer, more = "failed", f"{record['failure']}: {record['error']}", []
    else:
        mark, more = "differs" if record["differs"] else "right", record["differs"]
        answer = write_out(record["claims"])
    return [f"{record['case']}  {mark:<8} {' + '.join(record['queries']) or 'summary only':<18} "
            f"{answer}", *(f"{'':<32}{line}" for line in more)]


def save(path, version, records, **more):
    """Write the full records once, and more at the top. A saved result is never overwritten."""
    if path.exists():
        print(f"\n{path} exists already. It was left unchanged.")
        return 1
    code = hashlib.sha256(Path(rules.__file__).read_bytes()).hexdigest()
    head = {"policy": "rules", "policy_sha256": code, "dataset": version} | more
    lines = [json.dumps(record) for record in records]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{\n" + "".join(f'"{name}": {json.dumps(value)},\n'
                                        for name, value in head.items())
                        + '"cases": [\n' + ",\n".join(lines) + "\n]\n}\n", encoding="utf-8")
    except OSError as error:
        print(f"\nThe result was not saved: {error}")
        return 1
    print(f"\nSaved in {path}")
    return 0


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("cases", nargs="*", metavar="CASE",
                     help="cases to run, with their evidence on the screen. The default is all.")
    cli.add_argument("--save", type=Path, metavar="FILE",
                     help="write the full records of all cases to a new file")
    args = cli.parse_args(argv)
    if args.save and args.cases:
        cli.error("--save needs a run of all cases, so leave out their names")
    try:
        version, seen, key = load_cases()
    except (OSError, ValueError) as error:
        print(f"Nothing was run: {error}")
        return 1
    names = list(dict.fromkeys(name.upper() for name in args.cases)) or list(seen)
    if unknown := [name for name in names if name not in seen]:
        cli.error(f"there is no development case {', '.join(unknown)}")

    records = []
    for record in run_rules({name: seen[name] for name in names}, key,
                            show if args.cases else quiet):
        records.append(record)
        print(*[""] * bool(args.cases), *describe(record), sep="\n")

    failed = sum(record["status"] == "failed" for record in records)
    right = sum(not record["differs"] for record in records)
    queries = sum(len(record["queries"]) for record in records)
    print(f"\n{right} of {len(records)} answers agree with the key. "
          f"Failed runs: {failed}. Queries: {queries}.")
    return save(args.save, version, records) if args.save else 0


if __name__ == "__main__":
    raise SystemExit(main())

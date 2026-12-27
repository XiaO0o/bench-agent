"""Diagnose one record. Show each step of the policy, and where the sources show what it says.

Nothing here uses a network. What a model says comes from a run that live.py has saved.
"""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path
from textwrap import wrap

from agent import FAILURES, practise
from batch import run_case
from cases import as_run, part_of, visible
from database import DATABASE, load_run, open_database, text
from dataset import SIDES, load_cases, load_frozen
from evidence import visible_counts
from findings import CAUSES, FINDINGS, LIMITS, NEEDED
from lab import span
from locate import locate
from model import FINAL, QUERIES, RESULTS, VERSIONS, find_saved, play_back, words
from rules import decide, judge

SHOWN = 10  # Lines printed from a long list. The rest is only counted.


def find(name, path):
    """Return a record, its row in the frozen dataset if it is a case, and the version of that.

    A name is a case such as D or a capture such as day7/sync-a-v2. Raise ValueError if it
    cannot be diagnosed. Nothing held out can be, until the final evaluation has run.
    """
    version, seen, _ = load_cases()
    row = next((row for row in load_frozen()["cases"] if name.upper() == row["case"]
                or row["kind"] != "synthetic" and name == row["source"]), None)
    side, closed = row["split"] if row else None, not (FINAL / "rules.json").exists()
    if side == "held_out" and closed:
        raise ValueError(f"{name} is held out until the final evaluation")
    if side == "held_out":
        _, seen, _ = load_cases(side)
    recorded, made_up, *_ = SIDES[side or "development"]
    if row and row["kind"] == "synthetic":
        run = as_run(made_up[row["case"]][1])
    else:
        source = recorded[row["case"]] if row else name
        run_key, *part = [source] if isinstance(source, str) else source
        with closing(open_database(path)) as db:
            run = load_run(db, run_key)
        if run is None:
            raise ValueError(f"the database has no capture {run_key}. To store all registered "
                             "ones, run: python3 -B bench/database.py import")
        if run["split"] == "held_out" and closed:
            raise ValueError(f"{name} is held out until the final evaluation")
        run = part_of(run, *part) if part else run
    if row and visible(run) != seen[row["case"]]:
        raise ValueError(f"the source of case {row['case']} differs from dataset version {version}")
    return run, row, version


def origin(run, row, version):
    """Say what a record is. None of this is ever shown to a policy."""
    case = f"case {row['case']} of dataset version {version}, " if row else ""
    if row and row["kind"] == "derived":
        return [f"Record    {case}a part of a recording: {row['source']}",
                f"{'':<10}Its frames were rebuilt from their numbers. Bytes count from its start"]
    if "files" not in run:
        where = "cases.py" if row["split"] == "development" else "held_out"
        return [f"Record    {case}made up in {where}: {row['source']}"]
    ending = {True: "finished normally", False: "stopped early", None: "does not say how it ended"}
    return [f"Record    {case}recorded from the board: {run['run_key']}",
            f"Recorder  {ending[run['complete']]}"]


def amount(number, noun):
    return f"{number:,} {noun}{'' if number == 1 else 's'}"


def duration(seconds):
    return f"{seconds:.1f} s" if seconds >= 1 else f"{1000 * seconds:.2f} ms"


def cut(lines, indent):
    rest = len(lines) - SHOWN
    return [*lines[:SHOWN], f"{indent}... and {rest} more"] if rest > 0 else lines


def counts(run, summary):
    """List the counts. Their scope and source are for the reader, the policy gets neither."""
    verdict, evidence = judge(summary)
    return [*(f"{'*' if name in evidence else ' '} {name:<15} {text(entry['value']):<8} "
              f"{entry['scope']:<8} {entry['place']}"
              for name, entry in visible_counts(run).items()),
            f"  Counts alone: {verdict}, because of *"]


def rows(query, value):
    """List evidence as the policy got it."""
    lines = []
    for part in value:
        if query == "sequence":
            arrivals = span(part["position"], part["position"] + part["last"] - part["first"])
            numbers = span(part["first"], part["last"])
            lines.append(f"  arrival {arrivals:<14} number {numbers:<14} boot {part['boot']}")
        else:
            lines.append(f"  byte {part['offset']:<11} {amount(part['size'], 'byte')} after "
                         f"{amount(part['after'], 'frame')}, {part['reason']}: {part['preview']}")
    return cut(lines, "  ") or ["  nothing"]


def label(name, sentence):
    """Write a sentence next to its label, and go on below it if it is long."""
    return wrap(sentence, 90, initial_indent=f"    {name:<8}", subsequent_indent=" " * 12)


def answer(record, run):
    """Write out an answer: each finding, where the sources show it, and what it leaves open."""
    if record["status"] == "failed":
        return [f"  {record['failure']}: {FAILURES[record['failure']]}", f"  {record['error']}"]
    if not record["claims"]:
        unseen = [query for query in QUERIES if query not in record["queries"]]
        return ["  The evidence is not enough."
                + f" It never saw: {', '.join(unseen)}." * bool(unseen)]
    lines = []
    for finding, places in record["claims"].items():
        lines += wrap(f"{finding}: {(FINDINGS | CAUSES)[finding]}", 90,
                      initial_indent="  ", subsequent_indent="    ")
        shown = [(place, record["evidence"][place]) for place in places]
        lines += cut([f"    Place   {place}: {'never seen' if seen is None else seen} "
                      f"({locate(place, run)})" for place, seen in shown], "    ")
        if finding in FINDINGS:
            lines += label("Open", LIMITS[finding]) + label("Needed", NEEDED[finding])
        else:
            lines += label("Wrong", "This is a cause, and a recording never shows a cause.")
    return lines


def report(run, record, steps, said):
    """Write out what a policy got to see, step by step, and what it said at the end.

    said holds what a model wrote before each step after the first one, if that is to be shown.
    """
    parts = [("It gets the counts", counts(run, value)) if name == "summary" else
             (f"It looks up {name}", rows(name, value)) for name, value in steps]
    ending = "It answers" if record["status"] == "answered" else "It stops without an answer"
    parts.append((f"{ending} after {duration(record['seconds'])}", answer(record, run)))
    for (_, lines), text in zip(parts[1:], said):
        lines[:0] = label("Thinks", text or "(nothing was written)")
    return [line for number, (title, lines) in enumerate(parts, 1)
            for line in ("", f"{number}. {title}", *lines)]


def sources(run):
    """List the files behind a record, with the hash that tells which content was read."""
    if "files" not in run:
        return []
    lines = ["", "Sources in SensorBench (bench/samples has a copy of the JSON records)"]
    for role in ("summary", "raw"):
        file = run["files"][role]
        lines += ([f"  {role}: never archived"] if file["path"] is None else
                  [f"  {role}: {file['path']}", f"    {file['state']}, sha256 {file['sha256']}"])
    return lines


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    cli.add_argument("record", help="a case such as D, or a capture such as day7/sync-a-v2")
    cli.add_argument("--policy", choices=["rules", "manual", *VERSIONS], default="rules",
                     help="who decides: the rules, you by hand, a model that gets only the "
                          "summary, a model that can look things up with its tools, or the same "
                          "model with these tools described in other words")
    cli.add_argument("--words", action="store_true",
                     help="also show what the model wrote before each step")
    cli.add_argument("--saved", type=Path, metavar="FILE",
                     help="a saved run with the replies of the model. The default is to look for "
                          "it in results")
    cli.add_argument("--db", type=Path, default=DATABASE, help="database file")
    args = cli.parse_args(argv)
    if args.words and args.policy not in VERSIONS:
        cli.error("--words needs a model, such as --policy tools")
    try:
        run, row, version = find(args.record, args.db)
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f"Nothing was diagnosed: {error}")
        return 1
    if args.policy == "manual":
        if row is None or row["split"] == "held_out":
            cli.error("--policy manual needs a case from the development side. Nothing else can "
                      "be practised")
        practise(row["case"])
        return 0

    policy, about, seconds, calls = decide, "rules", None, []
    if args.policy != "rules":
        name = row["case"] if row else args.record
        try:
            folder = FINAL if row and row["split"] == "held_out" else RESULTS
            saved = args.saved or find_saved(folder, name, args.policy)
            policy, about, seconds, calls = play_back(saved, name, args.policy)
        except (OSError, ValueError) as error:
            print(f"Not tested: {error}. Only live.py asks a model, and that costs money.")
            return 1

    case, steps = visible(run), []
    record = run_case(case, policy, lambda *step: steps.append(step))
    if seconds is not None:  # The time the model took, not the time to play it back.
        record["seconds"] = seconds
    said = [words(call["reply"]) for call in calls if call["reply"]] if args.words else []
    print(*origin(run, row, version), f"Question  {case['question']}", f"Policy    {about}",
          *report(run, record, steps, said), *sources(run), sep="\n")
    return 0 if record["status"] == "answered" else 1


if __name__ == "__main__":
    raise SystemExit(main())

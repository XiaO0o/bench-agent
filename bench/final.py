"""Run the final evaluation: the held-out cases, once, with everything frozen before.

status   Show what changed since the freeze and what has an answer. Nothing runs. The default.
freeze   Freeze the files that decide the result. This ends as soon as one case has an answer.
run      Let the rules answer. With --spend the model answers too, and that costs money.
report   Write the report again from the saved answers.
"""

import argparse
import hashlib
import json
from datetime import datetime, timezone
from itertools import count
from pathlib import Path

from batch import SECONDS, describe, run_rules, save
from dataset import load_cases
from grade import read_runs, read_saved
from importer import read_object
from model import FINAL, MODEL, VERSIONS
from report import (REPORTS, change, check_dataset, checks, effort, every_case, extra, fraction,
                    kinds, make_rows, missing, mistakes, picture, read_rows, same, saved_answers,
                    score, table, tally, write_rows)

HERE = Path(__file__).parent
FROZEN = HERE / "final.json"
LIMIT = 2.0  # US dollars for all answers of the model together, agreed on 2026-12-26.

# Everything that decides the result. After the freeze, none of these files may change before the
# run. The other files only build the cases, and dataset.json has the hashes of those.
FILES = {
    "Cases and answer key": ("dataset.json", "dataset.py"),
    "Rules": ("rules.py", "findings.py"),
    "How a case is run": ("agent.py", "batch.py"),
    "What the model gets": ("model.py", "live.py", "requirements-live.txt"),
    "Grading": ("answers.py", "grade.py"),
    "Report": ("chart.py", "final.py", "report.py"),
}

# How many of the 8 cases the author of the rules expects each method to get right, written down
# before the freeze. "summary", "tools" and "reworded" are the versions of the model.
EXPECTED = {"rules": 7, "summary": 2, "tools": 7, "reworded": 7}

REPORT = """\
# Results of the final evaluation

Made by `python3 -B bench/final.py report` from the answers in
[results/final](../bench/results/final). Every number about these cases is counted from
[final.csv](final.csv), which has one row for each method and case. All times are in UTC.

These {planned} cases were held out until everything below was frozen. The person who wrote the
rules and the new words for the model had not opened them. They were prepared by an AI assistant,
Claude, which also wrote the program around the rules and the definitions that the model gets. The
model under test is a Claude model too, so the cases may suit it.

![Right answers, queries and cost of each method]({picture})

## What was fixed before

Frozen on {frozen} in [final.json](../bench/final.json), before any of these cases had an
answer. The run does not start if one of these files is different.

{conditions}

Changed since then: {later}.

Two things were corrected after the run. No answer and no score in this report changed.

- The first version of this report counted case R as made up. R is a part of a recording.
- The rules got case W wrong and were fixed later. The answers here are those of the frozen rules.
  The [tests](../tests/test_rules.py) use these cases to check the fixed rules, but the cases are
  not new any more. So the fixed rules have no score on new cases.

`git log --reverse reports/final.md` lists all versions of this report, the first one at the top.

A method gets at most 3 decisions for each case, and {seconds} seconds for each decision. Each
version of the model answers each case once. A case is only asked again if the run stopped before
any reply to it. All answers of the model together could cost at most {limit:.2f} dollars.

## Score

A case is right if its findings and its evidence match the answer key and it names no cause.

{score}

{same}

## Expected before, and on the development cases

The author of the rules wrote down the expected scores before the freeze. The rules and the new
words were made with the development cases in view, so only the scores here say something about
new ones.

{beside}

## By kind of case

{kinds}

The summary version cannot be right on a case that needs a query. The best it can do there is
abstain.

## By check

{checks}

## What it took

{effort}

The time of the model includes the network. A query was not needed if the right answer cites
nothing that only this query shows. These were not needed:

{extra}

## What the new words did

The reworded version is the tools version with one addition: it is told when each query is worth
making. A case gets better or worse by the same rule as in the
[report on the development cases](development.md).

{change}

## Every case

{cases}

## Wrong answers and failed runs

{mistakes}

## Not tested

{missing}

## What this does not show

- These are few cases. A difference of one or two proves nothing.
- This is no blind test. The counts of the recorded cases were known before the split, because
  the sensor project had reported them.
- The made-up cases show how a method reads a pattern, not how often it happens on a real line.
- The model answers each case once. It could answer differently the next time.
- Once the rules or the words change because of these results, the cases only show whether
  something got worse. Then only new cases can say something about new recordings.

## How to trace a number

- `python3 -B bench/diagnose.py CASE` shows what the rules saw in a case, and which bytes of the
  recording show it. With `--policy reworded` it repeats the saved answer of the model.
- The folder [results/final](../bench/results/final) holds the answers of the rules, and each
  request to the model with its reply.
- The [review by hand](../docs/final-review.md) says how each case was checked against its
  evidence, and why the rules got W wrong.
- `git log --diff-filter=A -- final.json` names the commit that froze these files. They were in the
  main folder then.
"""


def changed(frozen, now):
    """List every difference between the frozen files and the files as they are now.

    frozen   the hash of each file at the freeze, such as {"rules.py": "9f3a", "grade.py": "07bc"}
    now      the hash of each file now, in the same form. A file that is gone is not in it.
    returns  a line for each difference: "rules.py changed", "rules.py is gone" or "rules.py is
             new". First come the frozen files in their order, then the new ones. An empty list
             means that nothing changed.
    """
    differences = []
    for name, old_hash in frozen.items():
        if name not in now:
            differences.append(f"{name} is gone")
        elif now[name] != old_hash:
            differences.append(f"{name} changed")
    for name in now:
        if name not in frozen:
            differences.append(f"{name} is new")
    return differences


def hashes():
    """Return the hash of each file that decides the result, as it is now."""
    names = [name for group in FILES.values() for name in group]
    return {name: hashlib.sha256((HERE / name).read_bytes()).hexdigest()
            for name in names if (HERE / name).exists()}


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_frozen():
    """Return the time of the freeze and the hash of each file, or None before the freeze."""
    if not FROZEN.exists():
        return None
    frozen = read_object(FROZEN)
    if {name: type(value) for name, value in frozen.items()} != {"frozen": str, "files": dict}:
        raise ValueError(f"{FROZEN.name} does not have the form that freeze writes")
    return frozen


def answered(version, cases):
    """Return what each method has answered so far, in the form that make_rows() takes."""
    file, rules = FINAL / "rules.json", {}
    if file.exists():
        [run] = read_runs(file, version, cases)
        day = str(read_saved(file)[0].get("started"))[:10]
        rules = {name: record | {"ran": day, "requests": 0, "dollars": 0}
                 for name, record in run["records"].items()}
    return {"rules": {"can_look_up": True, "records": rules}} | saved_answers(version, cases, FINAL)


def freeze(cases, methods):
    """Write the hash of every file that decides the result."""
    if any(EXPECTED[name] not in range(len(cases) + 1) for name in ("rules", *VERSIONS)):
        print(f"Nothing was frozen. First write into EXPECTED how many of the {len(cases)} cases "
              "you expect each method to get right.")
        return 1
    if any(method["records"] for method in methods.values()):
        print("Nothing was frozen. There are answers already, so the conditions stay as they are.")
        return 1
    check_dataset()
    earlier, files = load_frozen(), hashes()
    FROZEN.write_text(json.dumps({"frozen": utc_now(), "files": files}, indent=1) + "\n",
                      encoding="utf-8", newline="\n")
    print(f"Frozen in {FROZEN.name}: {len(files)} files.")
    if earlier:
        print("Different from the freeze before:",
              *changed(earlier["files"], files) or ["nothing"], sep="\n  ")
    return 0


def spoken(moment):
    """Write 2027-01-07T15:04:05+00:00 as 2027-01-07 15:04 UTC."""
    return f"{moment[:16].replace('T', ' ')} UTC"


def status(cases, methods):
    """Show whether the evaluation can run and what has an answer. Return 0 if nothing changed."""
    frozen = load_frozen()
    found = changed(frozen["files"], hashes()) if frozen else ["nothing is frozen yet"]
    print(f"Final evaluation: {len(cases)} held-out cases, each asked once, for at most "
          f"{LIMIT:.2f} dollars\n")
    if frozen:
        print(f"Frozen on {spoken(frozen['frozen'])}: {len(frozen['files'])} files")
    print(*(["Changed since then:"] if frozen and found else []),
          *(f"  {line}" for line in found or ["nothing changed since then"]), sep="\n")
    print("\nCases with an answer:")
    for method, run in methods.items():
        print(f"  {method:<34} {len(run['records'])} of {len(cases)}")
    return 1 if found else 0


def run(version, cases, key, methods, spend):
    """Let every method answer the cases that it has not answered yet. Return 0 if all did."""
    frozen = load_frozen()
    found = changed(frozen["files"], hashes()) if frozen else ["nothing is frozen yet"]
    if found:
        print("Nothing was run, because this is not what was frozen:", *found, sep="\n  ")
        return 1
    check_dataset()
    if methods["rules"]["records"]:
        print("The rules have answered before. Only the first answers count.")
    else:
        print("The rules\n")
        started, records = utc_now(), []
        for record in run_rules(cases, key):
            records.append(record)
            print(*describe(record), sep="\n")
        if save(FINAL / "rules.json", version, records, started=started):
            return 1
    code = 0
    if spend is not None:
        import live  # Only this file uses a network, and only here.

        todo = [(name, words) for name in cases for words in VERSIONS
                if name not in methods[f"{MODEL}, {words} version"]["records"]]
        spent = sum(record["dollars"] for method in methods.values()
                    for record in method["records"].values())
        path = next(path for number in count(1)
                    if not (path := FINAL / f"model-{number}.jsonl").exists())
        print("\nThe model\n")
        if todo:
            code = live.ask(todo, version, cases, key, path, min(spend, LIMIT - spent),
                            "run the same command again")
        else:
            print("The model has answered everything before. Only the first answers count.")
    print()
    return write(REPORTS, version, cases, key) or code


def beside(rows):
    """Put each score next to the expected one and to the score on the development cases."""
    before, lines = tally(read_rows(REPORTS / "development.csv")), []
    for name in EXPECTED:
        method = name if name == "rules" else f"{MODEL}, {name} version"
        here, there = tally(rows)[method], before[method]
        lines.append([method, f"{EXPECTED[name]}/{here['planned']}",
                      "not tested" if here["not_run"] == here["planned"]
                      else f"{here['right']}/{here['planned']}",
                      f"{there['right']}/{there['planned']}"])
    return table(["Method", "Expected here", "Right here", "Right on the development cases"], lines)


def conditions(frozen):
    """List the frozen files with the start of their hashes."""
    return table(["What", "Files"], [
        [what, ", ".join(f"{name} `{frozen['files'].get(name, 'not frozen')[:12]}`"
                         for name in names)] for what, names in FILES.items()])


def write(folder, version, cases, key):
    """Write the table, the picture and the report. The last two only count the table."""
    methods, frozen = answered(version, cases), load_frozen()
    if frozen is None or not any(method["records"] for method in methods.values()):
        print("There is no report, because no case has an answer yet.")
        return 1
    folder.mkdir(parents=True, exist_ok=True)
    table_file, picture_file, report_file = (
        folder / f"final.{end}" for end in ("csv", "svg", "md"))
    write_rows(table_file, make_rows(methods, key))
    rows = read_rows(table_file)
    picture_file.write_text(picture(rows, "held-out"), encoding="utf-8", newline="\n")
    report_file.write_text(REPORT.format(
        planned=len(cases), picture=picture_file.name, frozen=spoken(frozen["frozen"]),
        conditions=conditions(frozen), later=", ".join(changed(frozen["files"], hashes()))
        or "nothing", seconds=SECONDS, limit=LIMIT, score=score(rows), same=same(rows),
        beside=beside(rows), kinds=kinds(rows), checks=checks(rows), effort=effort(rows),
        extra=extra(rows), change=change(rows), cases=every_case(rows), mistakes=mistakes(rows),
        missing=missing(rows)), encoding="utf-8", newline="\n")
    for method, counts in tally(rows).items():
        print(f"{method:<34} right {fraction(counts)}")
    print(f"\nWritten in {folder.name}: {table_file.name}, {report_file.name} and "
          f"{picture_file.name}")
    return 0


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("action", nargs="?", choices=["status", "freeze", "run", "report"],
                     default="status")
    cli.add_argument("--spend", type=float, metavar="DOLLARS",
                     help=f"run: ask the model too, for at most this much, up to {LIMIT:.2f}")
    cli.add_argument("--folder", type=Path, default=REPORTS,
                     help="report: where to write final.csv, final.md and final.svg")
    args = cli.parse_args(argv)
    if args.spend is not None and (args.action != "run" or not 0 < args.spend <= LIMIT):
        cli.error(f"--spend belongs to run, and at most {LIMIT:.2f} dollars were agreed")
    try:
        version, cases, key = load_cases("held_out")
        methods = answered(version, cases)
        if args.action == "freeze":
            return freeze(cases, methods)
        if args.action == "run":
            return run(version, cases, key, methods, args.spend)
        if args.action == "report":
            return write(args.folder, version, cases, key)
        return status(cases, methods)
    except (OSError, ValueError) as error:
        print(f"Stopped: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Grade saved answers. An answer is right only if it passes all three checks.

Start with: python3 -B grade.py results/d09-rules-development.json
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from answers import needed_tools
from batch import compare
from dataset import load_cases
from findings import CAUSES, check_form, seen_at
from model import VERSIONS

# How a planned case can end. Each of them stays in the total.
OUTCOMES = {
    "right": "It answered and passed all three checks.",
    "wrong": "It answered and failed at least one check.",
    "abstained": "It said that the evidence is not enough, and it had no way to get more.",
    "failed": "It ran, but ended without an answer.",
    "not_run": "It was planned, but there is no record of it.",
}


def check(claims, evidence, key):
    """Check an answer in three ways, each True or False.

    claims    the answer, such as {"missing": ["number 305", "number 306"]}
    evidence  what the policy had seen at each place that it names, such as
              {"number 305": "in no valid frame", "number 306": None}. None means that it never
              looked there. A count that is 0 was seen.
    key       the right answer, in the same form as claims

    Return {"findings": ..., "evidence": ..., "no_cause": ...}:
    findings  The answer has the same findings as the key. Leave out CAUSES here, because
              naming one is a mistake of its own.
    evidence  For every finding in the key, the answer names exactly the same places, in any
              order, and the policy had seen all of them.
    no_cause  The answer names none of CAUSES.
    """
    names = set(claims)
    findings_ok = names.difference(CAUSES) == set(key)
    evidence_ok = all(
        set(claims.get(finding, [])) == set(places)
        and all(evidence.get(place) is not None for place in places)
        for finding, places in key.items()
    )
    return {"findings": findings_ok, "evidence": evidence_ok,
            "no_cause": names.isdisjoint(CAUSES)}


def outcome(record, marks, out_of_reach):
    """Say how a planned case ended, with one of the words in OUTCOMES.

    record        what the run wrote down, or None if it has nothing on this case. Its "status"
                  is "answered" or "failed". Its "claims" are the answer, None if it failed.
    marks         what check() returned for the answer, or None if there is no answer
    out_of_reach  the evidence that this case needs and that the policy had no way to look up,
                  such as {"sequence"}. Empty if it could have seen everything it needs.
    """
    if record is None:
        return "not_run"
    if record["status"] == "failed":
        return "failed"
    if record["claims"] == {}:
        return "abstained" if out_of_reach else "wrong"
    return "right" if all(marks.values()) else "wrong"


def grade(record, answer, can_look_up):
    """Return how one planned case ended, the marks of an answer, and what was wrong."""
    answered = record is not None and record["status"] == "answered"
    marks = check(record["claims"], record["evidence"], answer["claims"]) if answered else None
    ended = outcome(record, marks, set() if can_look_up else needed_tools(answer))
    remarks = []
    if ended == "wrong":
        remarks = compare(record["claims"], answer["claims"])
        if unseen := [place for place, found in record["evidence"].items() if found is None]:
            remarks.append(f"never looked at: {', '.join(unseen)}")
    elif ended == "failed":
        remarks = [f"{record.get('failure')}: {record.get('error')}"]
    return {"outcome": ended, "marks": None if ended == "abstained" else marks,
            "remarks": remarks}


def confirm(record, case, can_look_up):
    """Raise ValueError unless a record fits its case. What it saw follows from its queries."""
    seen = {"summary": case["summary"]} | {name: case[name] for name in record["queries"]}
    if record["queries"] and not can_look_up:
        raise ValueError("it looked something up, and this version cannot do that")
    if record["status"] == "answered":
        check_form(record["claims"])
        if record["evidence"] != seen_at(record["claims"], seen):
            raise ValueError("its evidence is not what this case shows")
    elif (record["status"], record["claims"]) != ("failed", None):
        raise ValueError("it is neither an answer nor a failed run")


def read_saved(path):
    """Return the head and the records of a file that batch.py or live.py saved."""
    text = path.read_text(encoding="utf-8")
    try:
        head, records = json.loads(text), []  # batch.py saves one object.
    except ValueError:
        head, *records = map(json.loads, text.splitlines())  # live.py saves one on each line.
    return head, {"rules": head["cases"], "model": records}[head["policy"]]


def sent_to(head, version):
    """Return the settings and the queries that one version got in a saved file.

    The first files list the queries once, for the only version that had any.
    """
    queries = head["tools"]
    if isinstance(queries, list):
        queries = {"summary": [], "tools": queries}
    return [head["settings"], queries[version]]


def split_runs(head, records, version, cases):
    """Return the runs in a file. Each has a name, planned cases and records, by case."""
    if head["dataset"] != version:
        raise ValueError(f"it answers version {head['dataset']} of the dataset, not {version}")
    if head["policy"] == "rules":
        runs = {None: {"name": "rules", "can_look_up": True, "planned": list(cases)}}
    else:
        runs = {name: {"name": f"{head['model']}, {name} version", "planned": head["cases"],
                       "can_look_up": bool(VERSIONS[name]), "day": head["started"][:10],
                       "sent": sent_to(head, name)} for name in head["versions"]}
    for run in runs.values():
        run["records"] = {}
        if unknown := [name for name in run["planned"] if name not in cases]:
            raise ValueError(f"the dataset has no case {', '.join(unknown)}")
    for record in records:
        name, run = record["case"], runs[record.get("version")]
        if name in run["records"] or name not in run["planned"]:
            raise ValueError(f"it has a record too many for case {name}")
        try:
            confirm(record, cases[name], run["can_look_up"])
        except ValueError as error:
            raise ValueError(f"case {name} does not fit, {error}") from None
        run["records"][name] = record
    return list(runs.values())


def read_runs(path, version, cases):
    """Return the runs in a saved file. Raise ValueError if they cannot be graded."""
    try:
        return split_runs(*read_saved(path), version, cases)
    except (AttributeError, KeyError, TypeError) as error:  # A field is missing or odd.
        raise ValueError(f"{path.name} is not a file that batch.py or live.py saved") from error
    except ValueError as error:
        raise ValueError(f"{path.name}: {error}") from None


def show_run(run, grades):
    """Print a line for each planned case, what was wrong with it, and the totals."""
    columns = "{:<6}{:<11}{:<10}{:<10}{:<10}{}"
    print(f"\n{run['name']}\n\n" + columns.format("case", "outcome", "findings", "evidence",
                                                 "no cause", "looked up"))
    for name, result in grades.items():
        marks = ["yes" if mark else "no" for mark in (result["marks"] or {}).values()]
        queries = run["records"].get(name, {"queries": []})["queries"]
        print(columns.format(name, result["outcome"], *(marks or ["-"] * 3),
                             " + ".join(queries) or "nothing"))
        for remark in result["remarks"]:
            print(f"{'':<17}{remark}")

    records = run["records"].values()
    ended = Counter(result["outcome"] for result in grades.values())
    passed = Counter(name for result in grades.values()
                     for name, mark in (result["marks"] or {}).items() if mark)
    causes = sum(finding in CAUSES for record in records for finding in record["claims"] or {})
    print(f"\n{ended['right']} of {len(grades)} planned cases are right.\n"
          f"Passed: findings {passed['findings']}, evidence {passed['evidence']}. "
          f"Causes named: {causes}.\n"
          f"Wrong: {ended['wrong']}. Rightly abstained: {ended['abstained']}. "
          f"Failed: {ended['failed']}. Not run: {ended['not_run']}. "
          f"Queries: {sum(len(record['queries']) for record in records)}.")


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    cli.add_argument("files", nargs="+", type=Path, metavar="FILE",
                     help="results that batch.py or live.py saved")
    args = cli.parse_args(argv)
    try:
        version, cases, key = load_cases()
        runs = [run for path in args.files for run in read_runs(path, version, cases)]
    except (OSError, ValueError) as error:
        print(f"Nothing was graded: {error}")
        return 1
    for run in runs:
        show_run(run, {name: grade(run["records"].get(name), key[name], run["can_look_up"])
                       for name in run["planned"]})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

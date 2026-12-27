"""Compare all methods on the development cases. Write a table, a report and a picture of it.

Nothing here uses a network. The rules answer while this runs. What a model says comes from the
files that live.py has saved.
"""

import argparse
import csv
import hashlib
from pathlib import Path
from statistics import median

import rules
from answers import needed_tools
from batch import run_case
from chart import draw
from dataset import changes, faults, load_cases, load_frozen, rebuild, register
from findings import write_out
from grade import OUTCOMES, grade, read_runs
from model import EXPECTED, MODEL, QUERIES, RESULTS, VERSIONS, sent

REPORTS = Path(__file__).parents[1] / "reports"

# Each method in a few words.
ABOUT = {"rules": "Rules written by hand",
         f"{MODEL}, summary version": "Model, counts only",
         f"{MODEL}, tools version": "Model, can query",
         f"{MODEL}, reworded version": "Model, told when to query"}

REPORT = """\
# Results on the development cases

Made by `python3 -B bench/report.py` from version {version} of the dataset. Every number is counted
from [development.csv](development.csv), which has one row for each method and case.

The rules were written with these cases in view, so their score says little about new
recordings. The held-out cases were not used.

![Right answers, queries and cost of each method]({picture})

All versions of the model start with the counts of a recording. The summary version gets no more.
The tools version can also query the order of arrival and the errors. The reworded version can do
the same, and is told when each query is worth making. The rules make the same two queries.

## Score

A case is right if its findings and its evidence match the answer key and it names no cause.

{score}

{same}

## By kind of case

{kinds}

The summary version cannot be right on a case that needs a query. The best it can do there is
abstain.

## By check

{checks}

## What it took

{effort}

A date means that live.py asked the model on that day and saved its replies. No request was sent
to make this report. The time of the model includes the network and differs from day to day, so
only times of the same day can be compared.

A query was not needed if the right answer cites nothing that only this query shows. These were
not needed:

{extra}

## What one change did

The reworded version is the tools version with one addition: it is told when each query is worth
making. Nothing else differs. The new words were written after a look at what the first ones did
in these cases, so this does not show what they would do in new ones.

{words}

Two things were fixed before the reworded version was asked.

- What counts as better. Being right comes first. If both answers are right, fewer queries that
  were not needed are better. If neither is right, the case counts as the same.
- What the author of the words expected. Queries that are not needed: {extras}. Cases that get
  worse: {worse}.

{change}

## Every case

{cases}

## Wrong answers and failed runs

{mistakes}

## Not tested

{missing}

## What this does not show

- These are few cases. A difference of one or two proves nothing.
- The model was asked about each case once. It could answer differently the next time, so a small
  difference between two of its versions can be chance.
- The model was told what each finding means, by the author of the cases. This does not show how
  it would do without that.
- The made-up cases show how a method reads a pattern, not how often it happens on a real line.

## How to trace a number

- `python3 -B bench/diagnose.py D` shows what the rules saw in case D, and which bytes of the
  recording show it.
- The folder [results](../bench/results) holds every request to the model and every reply.
- The rules are the version of [rules.py](../bench/rules.py) with sha256 `{code}`.
"""


def tally(rows):
    """Count how the planned cases ended for each method.

    rows  one dict for each method and each planned case, with "method", "case" and "outcome"
          among others. The outcome is one of the words in OUTCOMES.

    Return the counts of each method, such as {"rules": {"planned": 16, "right": 15, "wrong": 1,
    "abstained": 0, "failed": 0, "not_run": 0}}. Every row counts as planned, however it ended.
    An outcome that never happened is there as 0.
    """
    totals = {}
    for row in rows:
        method = row["method"]
        if method not in totals:
            totals[method] = dict.fromkeys(["planned", *OUTCOMES], 0)
        totals[method]["planned"] += 1
        totals[method][row["outcome"]] += 1
    return totals


def same_cases(rows):
    """Return the names of the cases that every method ran, in the order of the rows.

    rows  as in tally(). A case that failed was run. A case that is "not_run", or that has no
          row for one of the methods, was not.
    """
    methods = set()
    ran_by_case = {}
    for row in rows:
        method = row["method"]
        case = row["case"]
        methods.add(method)
        if case not in ran_by_case:
            ran_by_case[case] = set()
        if row["outcome"] != "not_run":
            ran_by_case[case].add(method)
    return [case for case, ran in ran_by_case.items() if ran == methods]


def effect(before, after):
    """Say what a change did to one case: "better", "worse" or "same".

    before, after  the rows of this case without and with the change. row["outcome"] says how
                   the case ended, and not_needed(row) lists the queries that were not needed.

    Being right comes first. If only one of the two is right, the queries do not matter. If both
    are right, fewer queries that were not needed are better. If neither is right, return "same",
    because a wrong answer does not get better by being cheap.
    """
    before_right = before["outcome"] == "right"
    after_right = after["outcome"] == "right"
    if before_right != after_right:
        return "better" if after_right else "worse"
    if not before_right:
        return "same"

    before_extra = len(not_needed(before))
    after_extra = len(not_needed(after))
    if after_extra < before_extra:
        return "better"
    if after_extra > before_extra:
        return "worse"
    return "same"


def check_dataset():
    """Rebuild every case in a new database. Raise ValueError if one is not the frozen one."""
    built, _ = rebuild()
    current = register(built)
    if faults(built, current["cases"]) or changes(load_frozen(), current):
        raise ValueError("the cases are not the frozen ones. Run dataset.py to see what changed")


def saved_answers(version, cases, folder):
    """Return what each version of the model answered, by case, from all files of live.py.

    Raise ValueError if a case was asked twice, because only the first answer counts, or if a
    version did not get the settings and the words that the report shows for it.
    """
    found = {f"{MODEL}, {name} version": {"can_look_up": bool(queries), "records": {},
                                          "sent": sent(name)}
             for name, queries in VERSIONS.items()}
    for path in sorted(folder.glob("*.jsonl")):
        for run in read_runs(path, version, cases):
            whole = found.setdefault(run["name"], {"can_look_up": run["can_look_up"],
                                                   "records": {}, "sent": run.get("sent")})
            if twice := sorted(whole["records"].keys() & run["records"].keys()):
                raise ValueError(f"{path.name}: {run['name']} was asked before about case "
                                 f"{', '.join(twice)}")
            try:
                if whole["sent"] != run["sent"]:
                    raise ValueError(f"{path.name}: {run['name']} got other settings or words then")
                for name, record in run["records"].items():
                    whole["records"][name] = record | {
                        "ran": run["day"], "requests": len(record["calls"]),
                        "dollars": sum(call["dollars"] for call in record["calls"]),
                        "seconds": round(record["seconds"], 1)}
            except (KeyError, TypeError) as error:
                raise ValueError(f"{path.name} is not a complete file of live.py") from error
    return found


def make_rows(methods, key):
    """Grade every planned case of every method. A row holds text only, as the file does."""
    origins = {row["case"]: row for row in load_frozen()["cases"]}
    rows = []
    for method, run in methods.items():
        for name, answer in key.items():
            record = run["records"].get(name)
            result = grade(record, answer, run["can_look_up"])
            marks, needs = result["marks"] or {}, needed_tools(answer)
            row = {
                "method": method, "case": name,
                "kind": "made up" if origins[name]["kind"] == "synthetic" else "recorded",
                "source": origins[name]["source"],
                "needs": " + ".join(query for query in QUERIES if query in needs) or "counts",
                "expected": write_out(answer["claims"]), "answer": "",
                "outcome": result["outcome"],
                **{mark: {True: "yes", False: "no", None: ""}[marks.get(mark)]
                   for mark in ("findings", "evidence", "no_cause")},
                "remarks": " ".join("; ".join(result["remarks"]).split()),
                "looked_up": "", "queries": "", "requests": "", "dollars": "", "seconds": "",
                "ran": ""}
            if record:
                row |= {
                    "answer": "" if record["claims"] is None else write_out(record["claims"]),
                    "looked_up": " + ".join(record["queries"]),
                    "queries": str(len(record["queries"])), "requests": str(record["requests"]),
                    "dollars": f"{record['dollars']:.6f}", "seconds": f"{record['seconds']:.1f}",
                    "ran": record["ran"]}
            rows.append(row)
    return rows


def write_rows(path, rows):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def read_rows(path):
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def table(head, lines):
    """Return a Markdown table."""
    return "\n".join(f"| {' | '.join(line)} |" for line in (head, ["---"] * len(head), *lines))


def ending(name):
    return name.replace("_", " ")


def fraction(counts):
    """Return a score such as 3/4, and how the other cases ended."""
    return f"{counts['right']}/{counts['planned']}" + "".join(
        f", {counts[name]} {ending(name)}" for name in OUTCOMES
        if name != "right" and counts[name])


def score(rows):
    rest = [name for name in OUTCOMES if name != "right"]
    return table(["Method", "Right", *(ending(name).capitalize() for name in rest)],
                 [[method, f"{counts['right']}/{counts['planned']}",
                   *(str(counts[name]) for name in rest)]
                  for method, counts in tally(rows).items()])


def same(rows):
    """Compare the methods on the cases that all of them ran. Leave out those that never ran."""
    planned = len({row["case"] for row in rows})
    never = [method for method, counts in tally(rows).items() if counts["not_run"] == planned]
    rows = [row for row in rows if row["method"] not in never]
    note = f"Left out here, because it never ran: {'; '.join(never)}.\n\n" if never else ""
    names = same_cases(rows)
    if not names or len(tally(rows)) < 2:
        return note + "No case was run by two methods or more, so there is nothing to compare."
    counts = tally([row for row in rows if row["case"] in names])
    if len(names) == planned:
        text = f"Every method ran all {planned} cases, so this compares them on the same ones."
    else:
        text = (f"Only {len(names)} of the {planned} cases were run by every method: "
                f"{', '.join(names)}. A fair comparison uses no others.\n\n"
                + table(["Method", "Right on the same cases"],
                        [[method, fraction(count)] for method, count in counts.items()]))
    best = [method for method, count in counts.items() if count["right"] == count["planned"]]
    if len(best) > 1:
        text += (f"\n\nRight on all of them: {'; '.join(best)}.\nThese cases cannot show which one "
                 "is more accurate.")
    return note + text


def kinds(rows):
    """Split the scores by what a case needs, and by where it comes from."""
    parts = {
        "The counts are enough": tally([row for row in rows if row["needs"] == "counts"]),
        "Needs a query": tally([row for row in rows if row["needs"] != "counts"]),
        "Recorded": tally([row for row in rows if row["kind"] == "recorded"]),
        "Made up": tally([row for row in rows if row["kind"] == "made up"])}
    return table(["Method", *parts], [
        [method, *(fraction(part[method]) if part else "-" for part in parts.values())]
        for method in tally(rows)])


def checks(rows):
    """Count the answers that got marks, and which of the three checks they passed."""
    lines = []
    for method in tally(rows):
        marked = [row for row in rows if row["method"] == method and row["findings"]]
        passed = {mark: sum(row[mark] == "yes" for row in marked)
                  for mark in ("findings", "evidence", "no_cause")}
        lines.append([method, str(len(marked)), str(passed["findings"]), str(passed["evidence"]),
                      str(len(marked) - passed["no_cause"])])
    return table(["Method", "Answers checked", "Findings right", "Evidence right",
                  "Named a cause"], lines)


def not_needed(row):
    """Return the queries that show nothing the right answer cites."""
    return [query for query in row["looked_up"].split(" + ")
            if query not in ("", *row["needs"].split(" + "))]


def extra(rows):
    """List the queries that were not needed, with their cases."""
    found = {}
    for row in rows:
        for query in not_needed(row):
            found.setdefault(row["method"], {}).setdefault(query, []).append(row["case"])
    return "\n".join(f"- {method}: " + "; ".join(
        f"{query} for {', '.join(names)}" for query, names in queries.items())
        for method, queries in found.items()) or "None."


def words():
    """Show what the two versions are told about each query."""
    return table(["Query", "Tools version", "Reworded version"], [
        [name, *(offered[name]["description"].replace("|", "\\|")
                 for offered in (VERSIONS["tools"], VERSIONS["reworded"]))] for name in QUERIES])


def change(rows):
    """Compare the two versions that differ in these words, on every case that both ran."""
    before, after = ({row["case"]: row for row in rows
                      if row["method"] == f"{MODEL}, {version} version"}
                     for version in ("tools", "reworded"))
    both = same_cases([*before.values(), *after.values()]) if before and after else []
    if not both:
        return "No case was run by both versions, so there is nothing to compare."
    found = {"better": [], "same": [], "worse": []}
    for name in both:
        found[effect(before[name], after[name])].append(name)
    extras = [sum(len(not_needed(some[name])) for name in both) for some in (before, after)]
    return (f"Both versions ran {len(both)} of the {len(before)} cases. Queries that were not "
            f"needed: {extras[0]} with the first words, {extras[1]} with the new ones.\n\n"
            + table(["With the new words", "Number of cases", "Cases"], [
                [word.capitalize(), str(len(names)), ", ".join(names) or "-"]
                for word, names in found.items()]))


def duration(seconds):
    return "under 0.1" if seconds < 0.05 else f"{seconds:.1f}"


def total(rows):
    """Add up what the answers of one method took. The rows are those of the cases it ran."""
    return {"queries": sum(int(row["queries"]) for row in rows),
            "extra": sum(len(not_needed(row)) for row in rows),
            "requests": sum(int(row["requests"]) for row in rows),
            "dollars": sum(float(row["dollars"]) for row in rows)}


def ran(rows):
    """Return the rows of the cases that were run, by method."""
    return {method: [row for row in rows if row["method"] == method and row["ran"]]
            for method in tally(rows)}


def effort(rows):
    """Show what the answers of each method took."""
    lines = []
    for method, mine in ran(rows).items():
        if not mine:
            lines.append([method, *["-"] * 6, "not tested"])
            continue
        took, seconds = total(mine), [float(row["seconds"]) for row in mine]
        lines.append([method, str(took["queries"]), str(took["extra"]), str(took["requests"]),
                      f"{took['dollars']:.4f}", duration(median(seconds)), duration(max(seconds)),
                      ", ".join(sorted({row["ran"] for row in mine}))])
    return table(["Method", "Queries", "Not needed", "Requests", "Dollars",
                  "Seconds per case, median", "Longest", "Answers from"], lines)


def picture(rows, side="development"):
    """Draw the scores, the queries and the cost of all methods next to each other."""
    methods, counts = [], tally(rows)
    for method, mine in ran(rows).items():
        took = total(mine)
        methods.append({
            "name": method, "about": ABOUT.get(method, "Another model"),
            "planned": counts[method]["planned"],
            "right": counts[method]["right"] if mine else None,
            "needed": took["queries"] - took["extra"], "extra": took["extra"],
            "dollars": took["dollars"]})
    return draw(f"The same {methods[0]['planned']} {side} cases, answered by each method", methods)


def every_case(rows):
    """Put the outcomes of all methods next to each other."""
    methods, lines = list(tally(rows)), {}
    for row in rows:
        findings = ", ".join(part.partition(":")[0] for part in row["expected"].split("; "))
        line = lines.setdefault(row["case"], [
            row["case"], f"{row['kind']}, {row['source']}", row["needs"], findings])
        line.append(ending(row["outcome"]))
    return table(["Case", "Source", "Needs", "Right findings", *methods], list(lines.values()))


def mistakes(rows):
    """Show what was wrong with each wrong answer, and why each failed run failed."""
    return "\n".join(f"- Case {row['case']}, {row['method']}, {row['outcome']}: {row['remarks']}. "
                     f"The right answer is {row['expected']}."
                     for row in rows if row["outcome"] in ("wrong", "failed")) or "None."


def missing(rows):
    names = {}
    for row in rows:
        if row["outcome"] == "not_run":
            names.setdefault(row["method"], []).append(row["case"])
    return "\n".join(f"- {method}: {', '.join(cases)}" for method, cases in names.items()) \
        or "Every method ran every planned case."


def write_report(rows, version, picture):
    """Return the whole report. Every score in it is counted from these rows."""
    code = hashlib.sha256(Path(rules.__file__).read_bytes()).hexdigest()
    return REPORT.format(version=version, code=code, picture=picture, score=score(rows),
                         same=same(rows), kinds=kinds(rows), checks=checks(rows),
                         effort=effort(rows), extra=extra(rows), words=words(),
                         extras=EXPECTED["not needed"], worse=EXPECTED["worse"],
                         change=change(rows), cases=every_case(rows), mistakes=mistakes(rows),
                         missing=missing(rows))


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    cli.add_argument("--folder", type=Path, default=REPORTS,
                     help="where to write development.csv, development.md and development.svg")
    args = cli.parse_args(argv)
    table_file, report_file, picture_file = (
        args.folder / f"development.{end}" for end in ("csv", "md", "svg"))
    try:
        check_dataset()
        version, cases, key = load_cases()
        now = {"ran": "this run", "requests": 0, "dollars": 0}
        answered = {name: run_case(case, rules.decide) | now for name, case in cases.items()}
        methods = {"rules": {"can_look_up": True, "records": answered}}
        methods |= saved_answers(version, cases, RESULTS)
        args.folder.mkdir(parents=True, exist_ok=True)
        write_rows(table_file, make_rows(methods, key))
        rows = read_rows(table_file)  # Count what the table says, and nothing else.
        picture_file.write_text(picture(rows), encoding="utf-8", newline="\n")
        report_file.write_text(write_report(rows, version, picture_file.name), encoding="utf-8",
                               newline="\n")
    except (OSError, ValueError) as error:
        print(f"No report was written: {error}")
        return 1
    for method, counts in tally(rows).items():
        print(f"{method:<34} right {fraction(counts)}")
    print(f"\nWritten in {args.folder.name}: {table_file.name}, {report_file.name} and "
          f"{picture_file.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Freeze the diagnosis cases, and check that they are fair and unchanged."""

import argparse
import hashlib
import json
import re
import tempfile
from contextlib import closing
from itertools import combinations
from pathlib import Path

import held_out
from answers import ANSWERS
from cases import CASES, MADE_UP, RECORDED, build_cases, count_sources
from database import import_into, load_run, open_database, row_counts
from findings import CAUSES, FINDINGS
from importer import EVIDENCE, import_all, read_object
from keycheck import problems
from manifest import MANIFEST

DATASET = Path(__file__).with_name("dataset.json")
VERSION = 1  # Raise this to freeze a changed set of cases.

# The two sides of the split: recordings, made-up streams, case file and answer file.
SIDES = {"development": (RECORDED, MADE_UP, CASES, ANSWERS),
         "held_out": (held_out.RECORDED, held_out.MADE_UP, held_out.CASES, held_out.ANSWERS)}


def shared_groups(cases):
    """Find the sources that are used on both sides of the split.

    Each case is a dict with "case", "group" and "split", among others. Return a dict from
    each shared group to the names of its cases, such as {"day9/a": ["E", "Y"]}. Two cases
    of one group are fine as long as both are on the same side.
    """
    names = {}
    splits = {}
    for case in cases:
        group = case["group"]
        names.setdefault(group, []).append(case["case"])
        splits.setdefault(group, set()).add(case["split"])

    shared = {}
    for group, sides in splits.items():
        if "development" in sides and "held_out" in sides:
            shared[group] = names[group]
    return shared


def shape(case):
    """Describe what a case shows apart from its numbering. A renumbered copy looks the same."""
    lowest = {}
    for part in case["sequence"]:
        lowest[part["boot"]] = min(part["first"], lowest.get(part["boot"], part["first"]))
    order = [(part["boot"], part["position"], part["first"] - lowest[part["boot"]],
              part["last"] - lowest[part["boot"]]) for part in case["sequence"]]
    ranges = [(part["offset"], part["size"], part["after"], part["reason"])
              for part in case["errors"]]
    return case["summary"], order, ranges


def look_alikes(seen):
    """Return each pair of cases that differ in nothing but their numbering."""
    shapes = {name: shape(case) for name, case in seen.items()}
    return [pair for pair in combinations(seen, 2) if shapes[pair[0]] == shapes[pair[1]]]


def leaks(case, secrets):
    """Return every secret word or sentence that a policy could read in a case."""
    text = json.dumps(case)
    return [secret for secret in secrets
            if secret and re.search(rf"(?<!\w){re.escape(secret)}(?!\w)", text)]


def load_side(split):
    """Return the stored cases and the answer key of one side."""
    *_, cases, answers = SIDES[split]
    return read_object(cases), read_object(answers)


def rebuild():
    """Import every capture into a new database, and build both sides from what it returns."""
    results = []
    with (tempfile.TemporaryDirectory() as folder,
          closing(open_database(Path(folder) / "fresh.db")) as db):
        for run_key, outcome, reason in import_into(db, import_all()):
            if outcome != "new":
                raise ValueError(f"{run_key} is {outcome}: {reason}")
            results.append({"run_key": run_key, "outcome": "imported",
                            "record": load_run(db, run_key)})
        rows = row_counts(db)
    built = {split: build_cases(recorded, made_up, split, results)
             for split, (recorded, made_up, *_) in SIDES.items()}
    return built, rows


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def register(built):
    """List every case with its side, its source and the hashes of its input and answer."""
    cases = []
    for split, (_, origins) in built.items():
        seen, key = load_side(split)
        cases += [{"case": name, "split": split} | origin
                  | {"input_sha256": digest(seen.get(name)), "answer_sha256": digest(key.get(name))}
                  for name, origin in origins.items()]
    files = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
             for path in (MANIFEST, EVIDENCE)}
    return {"version": VERSION, "files": files, "cases": cases}


def faults(built, cases):
    """List everything that would make a result unfair or impossible to check.

    A stored case only has to equal the rebuilt one. All other checks look at the rebuilt one.
    """
    found, everything = [], {}
    for split, (rebuilt, origins) in built.items():
        seen, key = load_side(split)
        everything |= rebuilt
        found += [f"case {name}: the case file does not match its source"
                  for name in seen | rebuilt if seen.get(name) != rebuilt.get(name)]
        found += [f"case {name}: there is an answer but no case"
                  for name in key if name not in rebuilt]
        for name, case in rebuilt.items():
            wrong = problems(case, key.get(name))
            found += [f"case {name}: {problem}" for problem in wrong]
            secrets = [name, *origins[name].values(), *FINDINGS, *CAUSES]
            secrets += [] if wrong else [key[name]["trap"]]
            found += [f"case {name}: a policy can read '{secret}'"
                      for secret in leaks(case, secrets)]
    found += [f"cases {one} and {other} look the same apart from their numbering"
              for one, other in look_alikes(everything)]
    found += [f"group {group} is on both sides: {', '.join(sorted(names))}"
              for group, names in shared_groups(cases).items()]
    return found


def load_frozen():
    """Return the frozen version, or None if there is none yet."""
    if not DATASET.exists():
        return None
    frozen = read_object(DATASET)
    form = {name: type(value) for name, value in frozen.items()}
    if form != {"version": int, "files": dict, "cases": list} or not all(
            isinstance(row, dict) and isinstance(row.get("case"), str) for row in frozen["cases"]):
        raise ValueError(f"{DATASET.name} does not have the form that --freeze writes")
    return frozen


def load_cases(split="development"):
    """Return the frozen version, and the cases and the answer key of one side.

    Refuse to go on if a case or an answer is not the frozen one. Results of the same version
    always answer the same questions.
    """
    frozen = load_frozen()
    if frozen is None:
        raise ValueError(f"{DATASET.name} does not exist yet, so nothing is frozen")
    seen, key = load_side(split)
    rows = {row["case"]: row for row in frozen["cases"] if row.get("split") == split}
    changed = [name for name in rows | seen | key
               if [rows.get(name, {}).get(field) for field in ("input_sha256", "answer_sha256")]
               != [digest(seen.get(name)), digest(key.get(name))]]
    if changed:
        raise ValueError(f"these cases are not the ones frozen as version {frozen['version']}: "
                         f"{', '.join(changed)}. Run dataset.py to see what changed")
    if not rows:
        raise ValueError(f"version {frozen['version']} has no {split} cases")
    return frozen["version"], seen, key


def changes(frozen, current):
    """Name everything that differs from the frozen version."""
    if frozen is None:
        return [f"{DATASET.name} does not exist yet, so nothing is frozen"]
    found = [f"{name} changed" for name in frozen["files"] | current["files"]
             if frozen["files"].get(name) != current["files"].get(name)]
    old, new = ({row["case"]: row for row in version["cases"]} for version in (frozen, current))
    for name in old | new:
        if name not in new:
            found.append(f"case {name} is gone")
        elif name not in old:
            found.append(f"case {name} is new")
        else:
            found += [f"case {name}: its {field.removesuffix('_sha256')} changed"
                      for field in old[name] | new[name]
                      if old[name].get(field) != new[name].get(field)]
    if frozen["version"] != current["version"]:
        found.append(f"version {frozen['version']} is frozen, but this is {current['version']}")
    if not found and frozen != current:
        found.append(f"{DATASET.name} was edited by hand")
    return found


def freeze(frozen, current):
    """Write the list. A frozen version is never edited, only followed by the next one."""
    if frozen is not None:
        found = changes(frozen, current)
        if found and frozen["version"] >= current["version"]:
            found.append(f"version {frozen['version']} stays as it is. Raise VERSION instead")
        if not found or frozen["version"] >= current["version"]:
            return found
    lines = [json.dumps(row) for row in current["cases"]]
    DATASET.write_text(
        f'{{\n"version": {current["version"]},\n"files": {json.dumps(current["files"])},\n'
        '"cases": [\n' + ",\n".join(lines) + "\n]\n}\n", encoding="utf-8")
    return []


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--freeze", action="store_true", help="freeze this version of the cases")
    args = cli.parse_args(argv)
    try:
        frozen = load_frozen()
        built, rows = rebuild()
        current = register(built)
        found = faults(built, current["cases"])
    except (OSError, ValueError) as error:
        print(f"The cases cannot be checked: {error}")
        return 1
    print(f"Dataset version {current['version']}, rebuilt from a new database with "
          f"{rows['runs']} runs\n")
    for split in SIDES:
        rows = [row for row in current["cases"] if row["split"] == split]
        print(f"  {split:<12} {len(rows):>2} cases: {count_sources(rows)}")
    found = found or (freeze if args.freeze else changes)(frozen, current)
    if found:
        print("\nNot usable as it is:", *found, sep="\n  ")
        return 1
    print("\nNo source is on both sides. Every answer fits its evidence. No case shows where it "
          f"comes from.\nThe files are the ones frozen as version {current['version']}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

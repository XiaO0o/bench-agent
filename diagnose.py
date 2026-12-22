"""Report what one stored capture shows, and where each number comes from."""

import argparse
from pathlib import Path
from textwrap import fill

from database import DATABASE, load_run, open_database, text
from importer import FRAME_SIZE
from rules import CHECKS, judge

QUESTION = "Did the data arrive complete and in order?"

# A rule gets the same names for every source. A different format would give the source
# away. Each name lists the counts that may hold it, and no source states two of them.
PLACES = {
    "raw_bytes": [("capture", "raw_bytes")],
    "frames": [("capture", "frames"), ("window", "delivered")],
    "missing_seq": [("capture", "missing_seq"), ("window", "missing_seq")],
    "excluded": [("capture", "excluded"), ("window", "excluded")],
    "bad_crc": [("capture", "bad_crc"), ("session", "bad_crc")],
    "unparsed_bytes": [("session", "unparsed_bytes")],
}

# What would settle the matter if a verdict rests on one of these counts.
SENDER = "proof that the board was sending, such as its own counters"
ORDER = "the sequence numbers in the order they arrived"
BYTES = "the position and content of the bytes that could not be read"
NEEDED = {"raw_bytes": SENDER, "frames": SENDER, "missing_seq": ORDER, "excluded": ORDER,
          "bad_crc": BYTES, "unparsed_bytes": BYTES}

ENDINGS = {True: "The recorder finished normally, but ",
           False: "The recorder stopped early, and ", None: ""}


def visible_counts(run):
    """Return the counts a rule may see, each with its scope and the place it came from."""
    counts, seen = run["counts"], {}
    for name, keys in PLACES.items():
        seen[name] = {"value": None, "scope": "", "place": "not stated by the source"}
        for scope, source_name in keys:
            count = counts.get((scope, source_name))
            if count is not None:
                seen[name] = {"value": count["value"], "scope": scope, "role": count["role"],
                              "place": f"{count['role']}: {count['pointer']}"}

    # Only the recorder of Days 7 and 8 counts "incomplete". It expects data frames and
    # nothing else, so every other byte is left over. Its own error counts miss bytes
    # that do not look like the start of a frame.
    raw_bytes, frames = seen["raw_bytes"]["value"], seen["frames"]["value"]
    if ("capture", "incomplete") in counts and None not in (raw_bytes, frames):
        seen["unparsed_bytes"] = {"value": raw_bytes - FRAME_SIZE * frames, "scope": "capture",
                                  "place": f"raw_bytes - {FRAME_SIZE} * frames"}
    return seen


def amount(number, noun):
    if number is None:
        return f"an unknown number of {noun}s"
    return f"{number:,} {noun}{'' if number == 1 else 's'}"


def explain(run, seen, verdict, evidence):
    """Put the verdict into words, using only the counts that the rule named."""
    raw_bytes = amount(seen["raw_bytes"]["value"], "byte")
    frames = amount(seen["frames"]["value"], "valid frame")
    if seen["frames"]["scope"] == "window":
        frames += " of the measurement window"
    named = [name for name in seen if name in evidence]
    if verdict == "anomaly":
        found = "; ".join(f"{name} = {seen[name]['value']} ({CHECKS[name]})" for name in named)
        return (f"{frames} arrived. Not every check is 0: {found}. "
                "The counts do not show where this happened or what caused it.")
    if verdict == "no_anomaly":
        return (f"{frames} arrived, and every check is 0. A frame lost before the first "
                "or after the last one would not show up here.")
    if "frames" in named:
        return (f"{ENDINGS[run['complete']]}{raw_bytes} and {frames} arrived. "
                "That is not enough to show that the link works.")
    return (f"{frames} arrived, but nobody counted {', '.join(named)}. "
            "A check that was never made does not count as passed.")


def report(run):
    """Write the report of one run as text."""
    seen = visible_counts(run)
    verdict, evidence = judge({name: entry["value"] for name, entry in seen.items()})
    lines = [f"Capture   {run['run_key']}", f"Question  {QUESTION}", f"Verdict   {verdict}", "",
             fill(explain(run, seen, verdict, evidence), 88)]
    if verdict != "no_anomaly":
        needed = dict.fromkeys(NEEDED[name] for name in seen if name in evidence)
        lines += ["", "Still needed", *(f"  - {item}" for item in needed)]

    lines += ["", "What the rule saw (* decided the verdict)"]
    for name, entry in seen.items():
        mark = "*" if name in evidence else " "
        lines.append(f"{mark} {name:<14}  {text(entry['value']):<8} {entry['scope']:<8} "
                     f"{entry['place']}")

    lines += ["", "Source files in SensorBench (samples/ has a copy of the JSON records)"]
    for role in dict.fromkeys(entry["role"] for entry in seen.values() if "role" in entry):
        file = run["files"][role]
        lines += [f"  {role}: {file['path']}", f"    {file['state']}, sha256 {file['sha256']}"]
    return "\n".join(lines)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("run_key", help="for example day7/sync-a")
    cli.add_argument("--db", type=Path, default=DATABASE, help="database file")
    args = cli.parse_args(argv)
    db = open_database(args.db)
    try:
        run = load_run(db, args.run_key)
    finally:
        db.close()
    if run is None:
        print(f"{args.run_key} is not in the database. "
              "To fill it, run: python3 -B database.py import")
        return 1
    if run["split"] == "held_out":
        print(f"{args.run_key} is held out until the final evaluation.")
        return 1
    print(report(run))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Report what one stored capture shows, and where each number comes from."""

import argparse
from pathlib import Path
from textwrap import fill

from database import DATABASE, load_run, open_database, text
from evidence import visible_counts
from rules import CHECKS, judge
from sensorbench.decoder import FRAME_SIZE

QUESTION = "Did the data arrive complete and in order?"
SHOWN = 10  # Lines printed from a long list. The rest is only counted.

# What would settle the matter if an inconclusive verdict rests on one of these counts.
SENDER = "proof that the board was sending, such as its own counters"
ORDER = "the sequence numbers in the order they arrived"
BYTES = "the position and content of the bytes that could not be read"
NEEDED = {"raw_bytes": SENDER, "frames": SENDER, "missing_seq": ORDER, "excluded": ORDER,
          "bad_crc": BYTES, "unparsed_bytes": BYTES}

ENDINGS = {True: "The recorder finished normally, but ",
           False: "The recorder stopped early, and ", None: ""}

CUT_OFF = (" The leftover bytes are less than one frame, at the start or the end. The recording "
           "may have started or stopped in the middle of a frame, so they do not prove that one "
           "was lost.")


def is_cut_off(run):
    """Tell whether all leftover bytes lie where no whole frame fits before or after them."""
    size = run["files"]["raw"]["size_bytes"]
    return all(part["offset"] + part["size"] < FRAME_SIZE or part["offset"] > size - FRAME_SIZE
               for part in run["errors"])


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
        cut = named == ["unparsed_bytes"] and is_cut_off(run)
        return (f"{frames} arrived. Not every check is 0: {found}. "
                f"The evidence below shows where. It does not show the cause.{CUT_OFF * cut}")
    if verdict == "no_anomaly":
        return (f"{frames} arrived, and every check is 0. A frame lost before the first "
                "or after the last one would not show up here.")
    if "frames" in named:
        return (f"{ENDINGS[run['complete']]}{raw_bytes} and {frames} arrived. "
                "That is not enough to show that the link works.")
    return (f"{frames} arrived, but nobody counted {', '.join(named)}. "
            "A check that was never made does not count as passed.")


def shorten(lines):
    rest = len(lines) - SHOWN
    return lines if rest <= 0 else [*lines[:SHOWN], f"... and {rest} more"]


def list_evidence(run):
    """List the order of arrival and the errors, each with its place in the raw file."""
    if run["capture_state"] == "empty":
        return ["Evidence", "  none, because no bytes arrived"]
    order = [f"arrival {part['position']:<7} number {part['first_seq']} to {part['last_seq']}, "
             f"{amount(part['last_seq'] - part['first_seq'] + 1, 'frame')}, "
             f"from byte {part['offset']}" for part in run["sequence"]]
    errors = []
    for part in run["errors"]:
        end, size = part["offset"] + part["size"], run["files"]["raw"]["size_bytes"]
        where = "at the start" if part["offset"] == 0 else "at the end" if end == size else ""
        errors.append(f"byte {part['offset']:<10} {amount(part['size'], 'byte')} {where}".rstrip()
                      + f", {part['reason']}: {part['preview']}")
    return ["Evidence decoded from the raw file",
            "  sequence", *(f"    {line}" for line in shorten(order) or ["no frames"]),
            "  errors", *(f"    {line}" for line in shorten(errors) or ["no bytes left over"])]


def report(run):
    """Write the report of one run as text."""
    seen = visible_counts(run)
    verdict, evidence = judge({name: entry["value"] for name, entry in seen.items()})
    lines = [f"Capture   {run['run_key']}", f"Question  {QUESTION}", f"Verdict   {verdict}", "",
             fill(explain(run, seen, verdict, evidence), 88)]
    if verdict == "inconclusive":
        needed = dict.fromkeys(NEEDED[name] for name in seen if name in evidence)
        lines += ["", "Still needed", *(f"  - {item}" for item in needed)]

    lines += ["", "What the rule saw (* decided the verdict)"]
    for name, entry in seen.items():
        mark = "*" if name in evidence else " "
        lines.append(f"{mark} {name:<14}  {text(entry['value']):<8} {entry['scope']:<8} "
                     f"{entry['place']}")

    lines += ["", *list_evidence(run)]

    lines += ["", "Source files in SensorBench (samples/ has a copy of the JSON records)"]
    for role in ("summary", "raw"):
        file = run["files"][role]
        if file["path"] is None:
            lines.append(f"  {role}: never archived")
        else:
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

"""List every SensorBench capture and check its files. The source folder is only read."""

import argparse
import csv
import hashlib
import io
from collections import Counter
from pathlib import Path

MANIFEST = Path(__file__).with_name("manifest.csv")
FIELDS = ("run_key", "source_group", "split", "role", "path", "size_bytes", "sha256", "state")

# A whole experiment day goes to one side, so no board boot is on both.
HELD_OUT_DAYS = {"day8", "day10"}

# File names by role in two of the folder layouts.
DATA_ONLY = {"summary": "summary.json", "raw": "raw.bin", "samples": "samples.csv",
             "errors": "errors.csv", "memory": "post-capture.txt"}
EXPERIMENT = {"metadata": "run.json", "summary": "summary.json", "raw": "rx.bin",
              "commands": "tx.bin", "samples": "samples.csv.gz"}


def file_state(actual, recorded):
    """Compare the hash of the archived file with the hash its source recorded.

    Either one is None when it does not exist. A mismatch raises ValueError.
    """
    if actual is None and recorded is None:
        return "unrecorded"
    if actual is None:
        return "hash_only"
    if recorded is None:
        return "present"
    if actual != recorded:
        raise ValueError("File SHA-256 does not match the recorded hash")
    return "verified"


def capture(run_key, source_group, folder, files):
    day = run_key.split("/")[0]
    return {"run_key": run_key, "source_group": source_group,
            "split": "held_out" if day in HELD_OUT_DAYS else "development",
            "files": {role: name and f"{folder}/{name}" for role, name in files.items()}}


def list_captures(root):
    """Return every capture and its files. None marks a file that was never archived."""
    captures = [
        # The raw and CSV files in this folder came from the second capture.
        capture("day7/sync-a", "day7/sync-a", "results/day7",
                {"summary": "first-attempt.json", "raw": None, "samples": None, "errors": None}),
        capture("day7/sync-a-v2", "day7/sync-a-v2", "results/day7", DATA_ONLY),
        capture("day8/normal-b", "day8/normal-b", "results/day8/normal", DATA_ONLY),
        capture("day8/stress-b", "day8/stress-b", "results/day8/stress", DATA_ONLY),
    ]
    for variant in ("a", "b"):
        for part in ("first", "reopen"):  # Two connections in one board boot.
            captures.append(capture(
                f"day9/{variant}-{part}", f"day9/{variant}", f"results/day9/{variant}",
                {"summary": "summary.json", "raw": f"{part}-rx.bin",
                 "commands": f"{part}-tx.bin", "replies": "replies.txt"}))
    for day in ("day10", "day11"):  # Listed from disk, so only real runs appear.
        for file in sorted(Path(root).glob(f"results/{day}/runs/*/run.json")):
            run_id = file.parent.name
            variant = run_id.split("-")[1]  # 01-a-normal ran firmware A, in one boot per day.
            captures.append(capture(f"{day}/{run_id}", f"{day}/{variant}",
                                    f"results/{day}/runs/{run_id}", EXPERIMENT))
    return captures


def read_checksums(root):
    """Return the hashes recorded by the source, by path relative to root."""
    recorded = {}
    for listing in sorted(Path(root).glob("results/**/SHA256SUMS")):
        folder = listing.parent.relative_to(root).as_posix()
        for line in listing.read_text(encoding="utf-8").splitlines():
            sha256, name = line.split(maxsplit=1)
            recorded[f"{folder}/{name}"] = sha256
    return recorded


def register_file(root, path, recorded):
    """Measure one archived file. A file that is not there gets no size and no made-up hash."""
    file = Path(root) / path if path else None
    data = file.read_bytes() if file and file.is_file() else None
    actual = None if data is None else hashlib.sha256(data).hexdigest()
    try:
        state = file_state(actual, recorded)
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from None
    return {"state": state,
            "path": path if actual or recorded else None,
            "size_bytes": None if data is None else len(data),
            "sha256": actual or recorded}


def register(root):
    """Return one row for each file and one message for each file that fails its check."""
    recorded, rows, problems = read_checksums(root), [], []
    for run in list_captures(root):
        for role, path in run["files"].items():
            row = {name: run[name] for name in ("run_key", "source_group", "split")}
            try:
                rows.append(row | {"role": role} | register_file(root, path, recorded.get(path)))
            except ValueError as error:
                problems.append(str(error))
    return rows, problems


def to_csv(rows):
    text = io.StringIO()
    writer = csv.DictWriter(text, FIELDS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return text.getvalue()


def load_manifest(path=MANIFEST):
    """Return the registered captures in order, each with its files by role."""
    runs = {}
    with Path(path).open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            run = runs.setdefault(row["run_key"], {
                "run_key": row["run_key"], "source_group": row["source_group"],
                "split": row["split"], "files": {}})
            size = row["size_bytes"]
            run["files"][row["role"]] = {
                "path": row["path"] or None, "size_bytes": int(size) if size else None,
                "sha256": row["sha256"] or None, "state": row["state"]}
    for run_key, run in runs.items():
        if not {"summary", "raw"} <= run["files"].keys():
            raise ValueError(f"{Path(path).name} is incomplete: {run_key} needs a row for its "
                             "summary and one for its raw file")
    return list(runs.values())


def overview(rows):
    """Count the file states of each capture, then of the whole archive."""
    def count(states):
        return ", ".join(f"{number} {state}" for state, number in states.items())

    captures = {}
    for row in rows:
        captures.setdefault((row["run_key"], row["split"]), Counter())[row["state"]] += 1
    groups = {row["source_group"] for row in rows}
    return "\n".join([
        *(f"{run_key:<19} {split:<12} {count(states)}"
          for (run_key, split), states in captures.items()),
        f"\n{len(captures)} captures from {len(groups)} source groups, {len(rows)} file records",
        count(Counter(row["state"] for row in rows)),
    ])


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", type=Path, required=True, help="SensorBench checkout to read")
    cli.add_argument("--output", type=Path, default=MANIFEST, help="manifest to write")
    args = cli.parse_args(argv)
    rows, problems = register(args.root)
    print(overview(rows))
    if problems:
        print("\nRejected, nothing written:", *problems, sep="\n  ")
        return 1
    text = to_csv(rows)
    if args.output.exists() and args.output.read_text(encoding="utf-8") != text:
        print(f"\nConflict: {args.output.name} describes different files. It was left unchanged.")
        return 1
    args.output.write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Keep the imported captures in SQLite. Importing the same data again changes nothing."""

import argparse
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from importer import SAMPLES, import_all
from manifest import MANIFEST

DATABASE = Path(__file__).with_name("bench.db")

# The primary keys stop a run, a file or a count from being stored twice.
SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_key TEXT PRIMARY KEY,
    source_group TEXT NOT NULL,
    split TEXT NOT NULL CHECK (split IN ('development', 'held_out')),
    run_id TEXT,
    source_kind TEXT NOT NULL,
    complete INTEGER,
    variant TEXT,
    load TEXT,
    nominal_hz INTEGER,
    image_sha256 TEXT,
    boot_id INTEGER,
    window_start_us INTEGER,
    window_end_us INTEGER,
    capture_state TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS artifacts (
    run_key TEXT NOT NULL REFERENCES runs,
    role TEXT NOT NULL,
    path TEXT,
    size_bytes INTEGER,
    sha256 TEXT,
    state TEXT NOT NULL,
    PRIMARY KEY (run_key, role)
) STRICT;

CREATE TABLE IF NOT EXISTS counts (
    run_key TEXT NOT NULL REFERENCES runs,
    scope TEXT NOT NULL,
    name TEXT NOT NULL,
    value INTEGER,
    role TEXT NOT NULL,
    pointer TEXT NOT NULL,
    PRIMARY KEY (run_key, scope, name)
) STRICT;

CREATE TABLE IF NOT EXISTS import_log (
    at TEXT NOT NULL,
    run_key TEXT NOT NULL,
    outcome TEXT NOT NULL,
    detail TEXT
) STRICT;
"""

# A total stays null if any run of the group does not state the number.
CONDITIONS = """
SELECT source_group, variant, load, nominal_hz, COUNT(*) AS runs,
       CASE WHEN COUNT(frames.value) = COUNT(*) THEN SUM(frames.value) END AS frames,
       CASE WHEN COUNT(missing.value) = COUNT(*) THEN SUM(missing.value) END AS missing_seq
FROM runs
LEFT JOIN counts AS frames
    ON frames.run_key = runs.run_key AND frames.name IN ('frames', 'delivered')
LEFT JOIN counts AS missing
    ON missing.run_key = runs.run_key AND missing.name = 'missing_seq'
GROUP BY source_group, variant, load, nominal_hz
ORDER BY MIN(runs.rowid)
"""


def open_database(path=DATABASE):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA)
    return db


def insert(db, table, row):
    names = ", ".join(row)
    places = ", ".join(f":{name}" for name in row)
    db.execute(f"INSERT INTO {table} ({names}) VALUES ({places})", row)


def insert_run(db, run):
    """Write one run with its files and counts. If any row fails, none of them is kept."""
    key = {"run_key": run["run_key"]}
    with db:
        insert(db, "runs", {name: value for name, value in run.items()
                            if name not in ("files", "counts")})
        for role, file in run["files"].items():
            insert(db, "artifacts", key | {"role": role} | file)
        for (scope, name), count in run["counts"].items():
            insert(db, "counts", key | {"scope": scope, "name": name} | count)


def load_run(db, run_key):
    """Return the stored run, in the same form as an imported one. Return None if there is none."""
    row = db.execute("SELECT * FROM runs WHERE run_key = ?", (run_key,)).fetchone()
    if row is None:
        return None
    files = db.execute("SELECT role, path, size_bytes, sha256, state FROM artifacts"
                       " WHERE run_key = ?", (run_key,))
    counts = db.execute("SELECT scope, name, value, role, pointer FROM counts"
                        " WHERE run_key = ?", (run_key,))
    return dict(row) | {
        "files": {role: {"path": path, "size_bytes": size, "sha256": sha256, "state": state}
                  for role, path, size, sha256, state in files},
        "counts": {(scope, name): {"value": value, "role": role, "pointer": pointer}
                   for scope, name, value, role, pointer in counts}}


def store_run(db, run):
    """Store one run without ever replacing an earlier one."""
    stored = load_run(db, run["run_key"])
    if stored is None:
        insert_run(db, run)
        return "new"
    if stored == run:
        return "unchanged"
    return "conflict"


def differences(stored, incoming):
    """Name every value that differs between two versions of a run."""
    def flatten(run):
        flat = {name: value for name, value in run.items() if name not in ("files", "counts")}
        for role, file in run["files"].items():
            flat |= {f"files.{role}.{name}": value for name, value in file.items()}
        for (scope, name), count in run["counts"].items():
            flat |= {f"counts.{scope}.{name}.{part}": value for part, value in count.items()}
        return flat

    old, new = flatten(stored), flatten(incoming)
    return [f"{name}: {old.get(name)} -> {new.get(name)}"
            for name in old | new if old.get(name) != new.get(name)]


def import_into(db, results):
    """Store every readable run. Log each run that was added or refused, with the reason."""
    outcomes = []
    for result in results:
        run_key, outcome, detail = result["run_key"], result["outcome"], result.get("reason")
        if outcome == "imported":
            outcome = store_run(db, result["record"])
        if outcome == "conflict":
            detail = "\n".join(differences(load_run(db, run_key), result["record"]))
        if outcome != "unchanged":
            with db:
                insert(db, "import_log", {
                    "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "run_key": run_key, "outcome": outcome, "detail": detail})
        outcomes.append((run_key, outcome, detail))
    return outcomes


def row_counts(db):
    return {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("runs", "artifacts", "counts", "import_log")}


def text(value):
    return "unknown" if value is None else str(value)


def show_import(db, args):
    outcomes = import_into(db, import_all(args.root, args.manifest))
    for run_key, outcome, detail in outcomes:
        if outcome not in ("new", "unchanged"):
            print(f"{run_key}  {outcome}", *(detail or "").splitlines(), sep="\n    ")
    print(", ".join(f"{number} {outcome}"
                    for outcome, number in Counter(row[1] for row in outcomes).items()))
    print("rows:", ", ".join(f"{table} {number}" for table, number in row_counts(db).items()))
    return 0 if all(outcome in ("new", "unchanged") for _, outcome, _ in outcomes) else 1


def show_run(db, args):
    run = load_run(db, args.run_key)
    if run is None:
        print(f"{args.run_key} is not in the database.")
        return 1
    for name, value in run.items():
        if name not in ("files", "counts"):
            print(f"{name:<16} {text(value)}")
    print()
    for (scope, name), count in run["counts"].items():
        place = f"{count['role']}: {count['pointer']}"
        print(f"{scope:<8} {name:<18} {text(count['value']):<9} {place}")
    print()
    for role, file in run["files"].items():
        print(f"{role:<9} {file['state']:<11} {file['path'] or ''}".rstrip())
    return 0


def show_conditions(db, args):
    rows = db.execute(CONDITIONS)
    names = [column[0] for column in rows.description]
    for row in [names, *rows]:
        print(" ".join(f"{text(value):<14}" for value in row).rstrip())
    return 0


def show_log(db, args):
    for row in db.execute("SELECT * FROM import_log ORDER BY rowid"):
        print(f"{row['at']}  {row['run_key']}  {row['outcome']}",
              *(row["detail"] or "").splitlines(), sep="\n    ")
    return 0


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--db", type=Path, default=DATABASE, help="database file")
    commands = cli.add_subparsers(required=True)

    command = commands.add_parser("import", help="store all registered captures")
    command.add_argument("--root", type=Path, default=SAMPLES,
                         help="SensorBench checkout to read instead of the bundled samples")
    command.add_argument("--manifest", type=Path, default=MANIFEST, help="list of registered files")
    command.set_defaults(run=show_import)

    command = commands.add_parser("show", help="print one run and where each number comes from")
    command.add_argument("run_key", help="for example day11/03-b-52hz")
    command.set_defaults(run=show_run)

    command = commands.add_parser("conditions", help="total the frames of each test condition")
    command.set_defaults(run=show_conditions)

    command = commands.add_parser("log", help="print what was added or refused, and why")
    command.set_defaults(run=show_log)

    args = cli.parse_args(argv)
    db = open_database(args.db)
    try:
        return args.run(db, args)
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())

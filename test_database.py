"""Checks for the database. They run in memory or in a temporary folder."""

import hashlib
import io
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path

from database import (CONDITIONS, import_into, insert_run, load_run, main, open_database,
                      row_counts, store_run)
from importer import SAMPLES, import_all
from manifest import MANIFEST

RECORDS = {result["run_key"]: result["record"] for result in import_all()}
STRESS = "day8/stress-b"


def contents(db):
    """Return every stored run, file and count, for comparing two moments or two databases."""
    return {table: [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY 1, 2, 3")]
            for table in ("runs", "artifacts", "counts")}


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.db = self.new_database()

    def new_database(self):
        db = open_database(":memory:")
        self.addCleanup(db.close)
        return db


class TableTests(DatabaseTests):
    def test_every_run_comes_back_as_it_went_in(self):
        self.assertEqual(len(RECORDS), 23)
        for run_key, record in RECORDS.items():
            with self.subTest(run_key=run_key):
                insert_run(self.db, record)
                self.assertEqual(load_run(self.db, run_key), record)

    def test_a_run_that_was_never_stored_is_none(self):
        self.assertIsNone(load_run(self.db, STRESS))

    def test_unknown_is_stored_as_null(self):
        insert_run(self.db, RECORDS["day7/sync-a"])
        row = self.db.execute("SELECT boot_id IS NULL, complete FROM runs").fetchone()
        self.assertEqual(tuple(row), (1, 1))

    def test_a_failed_insert_leaves_nothing_behind(self):
        broken = deepcopy(RECORDS[STRESS])
        broken["counts"]["capture", "missing_seq"]["pointer"] = None  # The table requires one.
        with self.assertRaises(sqlite3.IntegrityError):
            insert_run(self.db, broken)
        self.assertEqual(set(row_counts(self.db).values()), {0})

    def test_the_tables_refuse_the_same_run_twice(self):
        insert_run(self.db, RECORDS[STRESS])
        with self.assertRaises(sqlite3.IntegrityError):
            insert_run(self.db, RECORDS[STRESS])

    def conditions(self, records):
        db = self.new_database()
        for record in records:
            insert_run(db, record)
        return {(row["source_group"], row["load"], row["nominal_hz"]):
                (row["runs"], row["frames"], row["missing_seq"]) for row in db.execute(CONDITIONS)}

    def test_totals_are_listed_by_condition(self):
        totals = self.conditions(RECORDS.values())
        self.assertEqual(len(totals), 13)
        self.assertEqual(totals["day8/stress-b", None, None], (1, 416, 412))
        self.assertEqual(totals["day9/a", None, None], (2, 76, None))  # Nobody counted gaps.
        self.assertEqual(totals["day10/a", "normal", 52], (3, 9945, 0))
        self.assertEqual(totals["day10/a", "delayed", 52], (3, 9849, 0))
        self.assertEqual(sum(runs for runs, _, _ in totals.values()), 23)

    def test_a_total_with_an_unknown_part_is_unknown(self):
        records = deepcopy([RECORDS[f"day10/{name}"] for name in ("01-a-normal", "04-a-normal")])
        records[1]["counts"]["window", "missing_seq"]["value"] = None
        self.assertEqual(self.conditions(records), {("day10/a", "normal", 52): (2, 6630, None)})


class StoreRunTests(DatabaseTests):
    def test_a_new_run_is_stored(self):
        self.assertEqual(store_run(self.db, RECORDS[STRESS]), "new")
        self.assertEqual(load_run(self.db, STRESS), RECORDS[STRESS])

    def test_the_same_run_again_is_unchanged(self):
        store_run(self.db, RECORDS[STRESS])
        before = contents(self.db)
        self.assertEqual(store_run(self.db, deepcopy(RECORDS[STRESS])), "unchanged")
        self.assertEqual(contents(self.db), before)

    def test_a_changed_run_is_a_conflict_and_the_old_one_stays(self):
        def change(place, value):
            changed = deepcopy(RECORDS[STRESS])
            part = changed
            for name in place[:-1]:
                part = part[name]
            part[place[-1]] = value
            return changed

        store_run(self.db, RECORDS[STRESS])
        before = contents(self.db)
        for place, value in [
            (("counts", ("capture", "missing_seq"), "value"), 0),
            (("counts", ("capture", "missing_seq"), "value"), None),
            (("files", "raw", "sha256"), "0" * 64),
            (("boot_id",), 0),  # The stored boot is unknown. Zero would be a claim.
            (("split",), "development"),
        ]:
            with self.subTest(place=place, value=value):
                self.assertEqual(store_run(self.db, change(place, value)), "conflict")
                self.assertEqual(contents(self.db), before)

    def test_other_runs_do_not_matter(self):
        store_run(self.db, RECORDS["day8/normal-b"])
        self.assertEqual(store_run(self.db, RECORDS[STRESS]), "new")


class ImportTests(DatabaseTests):
    def outcomes(self, db, results):
        return {run_key: outcome for run_key, outcome, _ in import_into(db, results)}

    def test_importing_twice_adds_no_row_at_all(self):
        first = self.outcomes(self.db, import_all())
        rows, stored = row_counts(self.db), contents(self.db)
        again = self.outcomes(self.db, import_all())
        self.assertEqual((set(first.values()), set(again.values())), ({"new"}, {"unchanged"}))
        self.assertEqual((row_counts(self.db), contents(self.db)), (rows, stored))
        self.assertEqual((rows["runs"], rows["artifacts"], rows["counts"]), (23, 110, 473))

    def test_rebuilding_gives_the_same_rows(self):
        other = self.new_database()
        import_into(self.db, import_all())
        import_into(other, reversed(import_all()))
        self.assertEqual(contents(self.db), contents(other))

    def test_one_conflict_is_explained_and_does_not_stop_the_rest(self):
        store_run(self.db, RECORDS[STRESS])
        results = import_all()
        changed = next(result for result in results if result["run_key"] == STRESS)
        changed["record"]["counts"]["capture", "missing_seq"]["value"] = 0
        outcomes = self.outcomes(self.db, results)
        self.assertEqual(outcomes.pop(STRESS), "conflict")
        self.assertEqual(set(outcomes.values()), {"new"})
        logged = self.db.execute("SELECT detail FROM import_log WHERE outcome = 'conflict'")
        self.assertEqual([row["detail"] for row in logged],
                         ["counts.capture.missing_seq.value: 412 -> 0"])

    def test_a_refused_run_is_logged_with_its_reason(self):
        refused = {"run_key": STRESS, "outcome": "missing", "reason": "summary.json does not exist"}
        self.assertEqual(self.outcomes(self.db, [refused]), {STRESS: "missing"})
        self.assertIsNone(load_run(self.db, STRESS))
        row = self.db.execute("SELECT run_key, outcome, detail FROM import_log").fetchone()
        self.assertEqual(tuple(row), (STRESS, "missing", "summary.json does not exist"))


class ChangedCopyTests(unittest.TestCase):
    """The whole path from files to database, with one number changed in a temporary copy."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        shutil.copytree(SAMPLES / "results", self.root / "results")
        self.path = "results/day8/stress/summary.json"
        original = (self.root / self.path).read_bytes()
        changed = original.replace(b'"missing_seq": 412', b'"missing_seq": 0')
        self.assertNotEqual(changed, original)
        (self.root / self.path).write_bytes(changed)
        self.hashes = [hashlib.sha256(data).hexdigest() for data in (original, changed)]
        self.assertEqual(self.command("import")[0], 0)

    def command(self, *words):
        with redirect_stdout(io.StringIO()) as output:
            code = main(["--db", str(self.root / "bench.db"), *words])
        return code, output.getvalue()

    def missing(self):
        code, output = self.command("show", STRESS)
        self.assertEqual(code, 0)
        return next(line for line in output.splitlines() if "missing_seq" in line).split()[2]

    def test_the_manifest_refuses_the_changed_file(self):
        code, output = self.command("import", "--root", str(self.root))
        self.assertEqual(code, 1)
        self.assertIn(f"{STRESS}  invalid\n    {self.path}: ", output)
        self.assertEqual(self.missing(), "412")

    def test_a_newly_registered_version_is_a_conflict(self):
        manifest = self.root / "manifest.csv"
        manifest.write_text(MANIFEST.read_text(encoding="utf-8").replace(*self.hashes),
                            encoding="utf-8")
        words = "import", "--root", str(self.root), "--manifest", str(manifest)
        code, output = self.command(*words)
        self.assertEqual(code, 1)
        self.assertIn("counts.capture.missing_seq.value: 412 -> 0", output)
        self.assertIn(f"files.summary.sha256: {self.hashes[0]} -> {self.hashes[1]}", output)
        self.assertEqual(self.missing(), "412")
        self.assertIn("conflict", self.command("log")[1])


if __name__ == "__main__":
    unittest.main()

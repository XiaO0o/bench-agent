"""Checks for the file manifest. None of them needs the SensorBench archive."""

import csv
import hashlib
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from importer import SAMPLES
from manifest import (HELD_OUT_DAYS, MANIFEST, file_state, list_captures, load_manifest, main,
                      read_checksums, register_file, to_csv)

HASH, OTHER = "a" * 64, "b" * 64
RAW = "results/day8/normal/raw.bin"
SUMMARY = "results/day8/normal/summary.json"


class FileStateTests(unittest.TestCase):
    def test_same_hash_is_verified(self):
        self.assertEqual(file_state(HASH, HASH), "verified")

    def test_file_without_a_recorded_hash_is_present(self):
        self.assertEqual(file_state(HASH, None), "present")

    def test_recorded_hash_without_a_file_is_hash_only(self):
        self.assertEqual(file_state(None, HASH), "hash_only")

    def test_nothing_at_all_is_unrecorded_not_verified(self):
        self.assertEqual(file_state(None, None), "unrecorded")

    def test_different_hashes_are_rejected(self):
        with self.assertRaises(ValueError):
            file_state(HASH, OTHER)


class SmallArchive(unittest.TestCase):
    """A few made-up files in a temporary folder, laid out like SensorBench."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.write(RAW, b"frames")
        self.write(SUMMARY, b"{}")
        self.write("results/day8/normal/SHA256SUMS",
                   f"{hashlib.sha256(b'frames').hexdigest()}  raw.bin\n{HASH}  samples.csv\n".encode())
        for run_id in ("07-b-delayed", "01-a-normal", "02-a-delayed"):
            self.write(f"results/day10/runs/{run_id}/run.json", b"{}")

    def write(self, path, data):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data)


class ListingTests(SmallArchive):
    def test_a_board_boot_is_never_on_both_sides(self):
        sides = {}
        for run in list_captures(self.root):
            sides.setdefault(run["source_group"], set()).add(run["split"])
        self.assertTrue(all(len(splits) == 1 for splits in sides.values()), sides)
        self.assertEqual(sides["day8/stress-b"], {"held_out"})
        self.assertEqual(sides["day7/sync-a-v2"], {"development"})

    def test_experiment_runs_come_from_disk(self):
        runs = [(run["run_key"], run["source_group"]) for run in list_captures(self.root)
                if run["run_key"].startswith("day10/")]
        self.assertEqual(runs, [("day10/01-a-normal", "day10/a"),
                                ("day10/02-a-delayed", "day10/a"),
                                ("day10/07-b-delayed", "day10/b")])

    def test_first_day7_capture_claims_no_raw_file(self):
        files = {run["run_key"]: run["files"] for run in list_captures(self.root)}
        self.assertIsNone(files["day7/sync-a"]["raw"])
        self.assertEqual(files["day7/sync-a-v2"]["raw"], "results/day7/raw.bin")

    def test_recorded_hashes_are_found_by_path(self):
        recorded = read_checksums(self.root)
        self.assertEqual(recorded["results/day8/normal/samples.csv"], HASH)
        self.assertNotIn(SUMMARY, recorded)


class RegisterTests(SmallArchive):
    def run_main(self):
        self.manifest = self.root / "manifest.csv"
        with redirect_stdout(io.StringIO()) as output:
            code = main(["--root", str(self.root), "--output", str(self.manifest)])
        return code, output.getvalue()

    def test_an_empty_file_is_not_a_missing_file(self):
        self.write("results/empty.bin", b"")
        empty = register_file(self.root, "results/empty.bin", None)
        self.assertEqual((empty["size_bytes"], empty["state"]), (0, "present"))
        self.assertEqual(empty["sha256"], hashlib.sha256(b"").hexdigest())
        for path in ("results/missing.bin", None):
            missing = register_file(self.root, path, None)
            self.assertEqual(missing, {"state": "unrecorded", "path": None,
                                       "size_bytes": None, "sha256": None})

    def test_hash_only_file_keeps_its_path_and_hash_but_no_size(self):
        path = "results/day8/normal/samples.csv"
        self.assertEqual(register_file(self.root, path, HASH), {
            "state": "hash_only", "path": path, "size_bytes": None, "sha256": HASH})

    def test_same_files_give_the_same_manifest(self):
        self.assertEqual(self.run_main()[0], 0)
        first = self.manifest.read_bytes()
        self.assertEqual(self.run_main()[0], 0)
        self.assertEqual(self.manifest.read_bytes(), first)
        self.assertNotIn(str(self.root).encode(), first)

    def test_a_changed_file_never_replaces_the_manifest(self):
        self.run_main()
        first = self.manifest.read_bytes()
        for path in (RAW, SUMMARY):  # One has a recorded hash, the other has none.
            with self.subTest(path=path):
                original = (self.root / path).read_bytes()
                self.write(path, b"changed")
                self.assertEqual(self.run_main()[0], 1)
                self.assertEqual(self.manifest.read_bytes(), first)
                self.write(path, original)

    def test_a_damaged_file_is_named(self):
        self.write(RAW, b"changed")
        code, output = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn(RAW, output)
        self.assertFalse(self.manifest.exists())


class SavedManifestTests(unittest.TestCase):
    """The manifest.csv kept in this project."""

    def setUp(self):
        with MANIFEST.open(newline="", encoding="utf-8") as file:
            self.rows = list(csv.DictReader(file))

    def test_every_capture_is_listed_once(self):
        files = [(row["run_key"], row["role"]) for row in self.rows]
        self.assertEqual(len(files), len(set(files)))
        self.assertEqual(len({run_key for run_key, _ in files}), 23)

    def test_the_split_has_not_moved(self):
        held_out = {row["run_key"].split("/")[0] for row in self.rows if row["split"] == "held_out"}
        development = {row["run_key"].split("/")[0] for row in self.rows} - held_out
        self.assertEqual((held_out, development), (HELD_OUT_DAYS, {"day7", "day9", "day11"}))

    def test_bundled_samples_are_the_registered_files(self):
        registered = {row["path"]: row["sha256"] for row in self.rows
                      if row["role"] in ("summary", "metadata")}
        files = [file for file in SAMPLES.glob("results/**/*") if file.is_file()]
        bundled = {file.relative_to(SAMPLES).as_posix():
                   hashlib.sha256(file.read_bytes()).hexdigest() for file in files}
        self.assertEqual(bundled, registered)

    def test_a_manifest_that_lost_a_row_is_refused(self):
        lines = MANIFEST.read_text(encoding="utf-8").splitlines(keepends=True)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "manifest.csv"
            for role in ("summary", "raw"):
                kept = [line for line in lines
                        if not line.startswith("day9/a-first,") or f",{role}," not in line]
                self.assertEqual(len(kept), len(lines) - 1)
                path.write_text("".join(kept), encoding="utf-8")
                with self.subTest(role), self.assertRaisesRegex(
                        ValueError, "manifest.csv is incomplete: day9/a-first"):
                    load_manifest(path)

    def test_reading_the_manifest_gives_back_its_rows(self):
        rows = [{"run_key": run["run_key"], "source_group": run["source_group"],
                 "split": run["split"], "role": role} | file
                for run in load_manifest() for role, file in run["files"].items()]
        self.assertEqual(to_csv(rows), MANIFEST.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()

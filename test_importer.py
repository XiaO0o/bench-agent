"""Checks for the importer. They run on the bundled samples and temporary copies."""

import json
import shutil
import tempfile
import unittest
from collections import defaultdict
from copy import deepcopy
from functools import reduce
from hashlib import sha256
from pathlib import Path

from importer import (SAMPLES, capture_state, describe, import_all, import_run,
                      read_documents)
from manifest import load_manifest

EMPTY = "results/day7/first-attempt.json"
RUNS = {run["run_key"]: run for run in load_manifest()}


def import_by_key(root=SAMPLES):
    return {result["run_key"]: result for result in import_all(root)}


class CaptureStateTests(unittest.TestCase):
    def check(self, expected, *pairs):
        for raw_bytes, frames in pairs:
            with self.subTest(raw_bytes=raw_bytes, frames=frames):
                self.assertEqual(capture_state(raw_bytes, frames), expected)

    def test_no_bytes_is_empty(self):
        self.check("empty", (0, 0))

    def test_bytes_without_a_valid_frame(self):
        self.check("no_frames", (1, 0), (31, 0))

    def test_any_valid_frame_is_framed(self):
        self.check("framed", (48, 1), (39745, 828))

    def test_missing_count_is_unknown_not_empty(self):
        self.check("unknown", (None, 0), (0, None), (None, None), (None, 828), (39745, None))


class SampleTests(unittest.TestCase):
    """All 23 captures, read from the bundled records."""

    @classmethod
    def setUpClass(cls):
        cls.records = {key: result["record"] for key, result in import_by_key().items()}

    def value(self, run_key, scope, name):
        return self.records[run_key]["counts"][scope, name]["value"]

    def test_complete_captures_are_told_apart(self):
        empty, framed = self.records["day7/sync-a"], self.records["day7/sync-a-v2"]
        self.assertTrue(empty["complete"] and framed["complete"])
        self.assertEqual((empty["capture_state"], framed["capture_state"]), ("empty", "framed"))
        self.assertEqual(self.value("day7/sync-a-v2", "capture", "raw_bytes"), 39745)
        self.assertEqual(self.value("day7/sync-a-v2", "capture", "frames"), 828)

    def test_empty_capture_claims_no_evidence_it_lacks(self):
        empty = self.records["day7/sync-a"]
        self.assertEqual(self.value("day7/sync-a", "capture", "frames"), 0)
        self.assertIsNone(empty["boot_id"])
        self.assertEqual(empty["files"]["raw"], {"state": "unrecorded", "path": None,
                                                 "size_bytes": None, "sha256": None})

    def test_day8_counts_match_the_source_and_stay_held_out(self):
        for key, frames, missing in (("day8/normal-b", 828, 0), ("day8/stress-b", 416, 412)):
            with self.subTest(key=key):
                self.assertEqual(self.value(key, "capture", "frames"), frames)
                self.assertEqual(self.value(key, "capture", "missing_seq"), missing)
                self.assertEqual(self.records[key]["split"], "held_out")

    def test_one_name_keeps_a_value_for_each_scope(self):
        reads = [self.value("day11/03-b-52hz", scope, "reads")
                 for scope in ("window", "session", "boot")]
        self.assertEqual(reads, [99465, 99822, 183744])

    def test_experiment_totals_match_the_reports(self):
        for day, total in (("day10", 39686), ("day11", 182355)):
            keys = [key for key in self.records if key.startswith(f"{day}/")]
            self.assertEqual(sum(self.value(key, "window", "delivered") for key in keys), total)

    def test_day9_connections_leave_unknown_what_nobody_stated(self):
        reopened = self.records["day9/a-reopen"]
        self.assertEqual((reopened["run_id"], reopened["complete"]), (None, None))
        self.assertNotIn(("capture", "missing_seq"), reopened["counts"])
        self.assertEqual(self.value("day9/a-reopen", "capture", "frames"), 15)
        self.assertEqual(self.value("day9/a-reopen", "boot", "reads"), 105)

    def test_every_count_is_found_at_the_place_it_names(self):
        for key, record in self.records.items():
            for (scope, name), count in record["counts"].items():
                file = record["files"][count["role"]]
                document = file if count["role"] == "raw" else json.loads(
                    (SAMPLES / file["path"]).read_text(encoding="utf-8"))
                found = reduce(lambda part, step: part[int(step) if step.isdigit() else step],
                               count["pointer"].split("."), document)
                self.assertEqual(found, count["value"], (key, scope, name))

    def test_a_source_group_is_one_board_boot(self):
        boots, groups = defaultdict(set), defaultdict(set)
        for record in self.records.values():
            if record["boot_id"] is not None:
                boots[record["source_group"]].add(record["boot_id"])
                groups[record["boot_id"]].add(record["source_group"])
        self.assertEqual(len(boots), 5)  # Days 7 and 8 name their boot only in the frames.
        self.assertTrue(all(len(found) == 1 for found in [*boots.values(), *groups.values()]))


class DescribeTests(unittest.TestCase):
    """Changed copies of real documents, without touching any file."""

    def describe(self, run_key, place=None, value=None):
        documents = deepcopy(read_documents(SAMPLES, RUNS[run_key]))
        if place:
            *parents, last = place.split(".")
            part = reduce(lambda part, step: part[int(step) if step.isdigit() else step],
                          parents, documents)
            part.pop(last) if value is None else part.update({last: value})
        return describe(RUNS[run_key], documents)

    def test_omitted_count_becomes_none(self):
        record = self.describe("day7/sync-a-v2", "summary.counts.frames")
        self.assertIsNone(record["counts"]["capture", "frames"]["value"])
        self.assertEqual(record["counts"]["capture", "raw_bytes"]["value"], 39745)
        self.assertEqual(record["capture_state"], "unknown")

    def test_wrong_or_contradictory_values_are_refused(self):
        for run_key, place, value in [
            ("day7/sync-a-v2", "summary.counts.frames", "828"),
            ("day7/sync-a-v2", "summary.counts.bad_crc", True),  # Equals 1, but is no count.
            ("day7/sync-a-v2", "summary.counts.missing_seq", -1),
            ("day7/sync-a-v2", "summary.counts.raw_bytes", 100),  # Too small for 828 frames.
            ("day7/sync-a-v2", "summary.counts.raw_bytes", 39746),  # raw.bin has 39,745 bytes.
            ("day7/sync-a-v2", "summary.counts.excluded", 5),  # 828 frames have 827 intervals.
            ("day7/sync-a-v2", "summary.source.kind", "guess"),
            ("day7/sync-a-v2", "summary.protocol", "UART v2"),
            ("day7/sync-a-v2", "summary.complete", "yes"),
            ("day9/a-first", "summary.first.frames", 74),  # 3,504 bytes hold 73 at most.
            ("day10/01-a-normal", "summary.metrics.duplicates", 1),  # One interval is missing.
            ("day10/01-a-normal", "metadata.variant", "B"),  # The summary says A.
        ]:
            with self.subTest(run_key=run_key, place=place, value=value):
                with self.assertRaises(ValueError):
                    self.describe(run_key, place, value)


class FileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        shutil.copytree(SAMPLES / "results", self.root / "results")

    def refused(self, run_key, outcome, path):
        result = import_by_key(self.root)[run_key]
        self.assertEqual(result["outcome"], outcome)
        self.assertTrue(result["reason"].startswith(path), result["reason"])
        self.assertNotIn("record", result)

    def test_missing_summary_is_not_an_empty_capture(self):
        (self.root / EMPTY).unlink()
        self.refused("day7/sync-a", "missing", EMPTY)

    def test_missing_setup_file_is_named(self):
        path = "results/day10/runs/01-a-normal/run.json"
        (self.root / path).unlink()
        self.refused("day10/01-a-normal", "missing", path)

    def test_changed_files_are_refused_by_name(self):
        for run_key, path in (("day7/sync-a", EMPTY), ("day7/sync-a-v2", "results/day7/raw.bin")):
            with self.subTest(path=path):
                (self.root / path).write_bytes(b"{}")
                self.refused(run_key, "invalid", path)

    def test_unusable_text_is_refused_by_name(self):
        run = deepcopy(RUNS["day7/sync-a"])
        for text in (b"", b"{", b"[]", b"\xff\xfe"):
            with self.subTest(text=text):
                (self.root / EMPTY).write_bytes(text)
                run["files"]["summary"]["sha256"] = sha256(text).hexdigest()
                result = import_run(self.root, run)
                self.assertEqual(result["outcome"], "invalid")
                self.assertTrue(result["reason"].startswith(EMPTY), result["reason"])


if __name__ == "__main__":
    unittest.main()

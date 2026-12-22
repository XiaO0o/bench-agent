"""Checks for the summary importer. They run on the bundled samples and temporary copies."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from importer import COUNTS, SAMPLES, capture_state, import_all, read_summary

EMPTY = "results/day7/first-attempt.json"
FRAMED = "results/day7/summary.json"


def import_by_key(root):
    return {run["run_key"]: run for run in import_all(root)}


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
    def setUp(self):
        self.runs = import_by_key(SAMPLES)

    def test_complete_captures_are_told_apart(self):
        empty, framed = self.runs["day7/sync-a"], self.runs["day7/sync-a-v2"]
        self.assertEqual((empty["run_id"], framed["run_id"]), ("sync-a", "sync-a-v2"))
        self.assertTrue(empty["complete"] and framed["complete"])
        self.assertEqual((empty["capture_state"], framed["capture_state"]), ("empty", "framed"))
        self.assertEqual((framed["counts"]["raw_bytes"], framed["counts"]["frames"]), (39745, 828))

    def test_empty_capture_claims_no_evidence_it_lacks(self):
        empty = self.runs["day7/sync-a"]
        self.assertEqual(empty["counts"]["frames"], 0)
        self.assertIsNone(empty["boot_id"])
        self.assertEqual(empty["files"]["raw"], {"state": "unrecorded", "path": None,
                                                 "size_bytes": None, "sha256": None})

    def test_day8_counts_match_the_source_and_stay_held_out(self):
        for key, frames, missing in (("day8/normal-b", 828, 0), ("day8/stress-b", 416, 412)):
            with self.subTest(key=key):
                run = self.runs[key]
                self.assertEqual((run["counts"]["frames"], run["counts"]["missing_seq"]),
                                 (frames, missing))
                self.assertEqual((run["capture_state"], run["split"]), ("framed", "held_out"))

    def test_samples_state_what_they_leave_out(self):
        files = self.runs["day8/stress-b"]["files"]
        self.assertEqual({role: file["state"] for role, file in files.items()},
                         {"summary": "present", "raw": "hash_only", "samples": "hash_only",
                          "errors": "hash_only", "memory": "unrecorded"})


class ReadingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        shutil.copytree(SAMPLES / "results", self.root / "results")
        self.path = self.root / FRAMED
        self.data = json.loads(self.path.read_text(encoding="utf-8"))

    def import_text(self, text):
        self.path.write_text(text, encoding="utf-8")
        return import_by_key(self.root)["day7/sync-a-v2"]

    def test_measured_zero_stays_zero(self):
        counts = read_summary(SAMPLES, EMPTY)["counts"]
        self.assertEqual(counts, dict.fromkeys(COUNTS, 0))

    def test_omitted_count_becomes_none(self):
        del self.data["counts"]["frames"]
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        counts = read_summary(self.root, FRAMED)["counts"]
        self.assertIsNone(counts["frames"])
        self.assertEqual(counts["raw_bytes"], 39745)

    def test_missing_summary_is_not_an_empty_capture(self):
        (self.root / EMPTY).unlink()
        run = import_by_key(self.root)["day7/sync-a"]
        self.assertEqual(run["outcome"], "missing")
        self.assertTrue({"counts", "capture_state", "complete"}.isdisjoint(run))

    def test_damaged_raw_file_is_named_and_imports_no_counts(self):
        (self.root / "results/day7/raw.bin").write_bytes(b"not the recorded bytes")
        run = import_by_key(self.root)["day7/sync-a-v2"]
        self.assertEqual(run["outcome"], "invalid")
        self.assertIn("results/day7/raw.bin", run["reason"])
        self.assertNotIn("counts", run)

    def test_unusable_text_is_invalid(self):
        for text in ("", "{", "[]", '{"variant": "A", "first": {}, "reopen": {}}'):
            with self.subTest(text=text):
                run = self.import_text(text)
                self.assertEqual(run["outcome"], "invalid")
                self.assertTrue(run["reason"].startswith(FRAMED), run["reason"])
                self.assertNotIn("counts", run)

    def test_wrong_or_contradictory_values_are_invalid(self):
        for section, name, value in [
            ("counts", "frames", "828"),
            ("counts", "bad_crc", True),  # True equals 1 in Python but is not a count.
            ("counts", "missing_seq", -1),
            ("counts", "raw_bytes", 100),  # Too small for 828 frames.
            ("counts", "excluded", 5),  # 827 + 5 intervals cannot come from 828 frames.
            ("source", "kind", "guess"),
        ]:
            with self.subTest(name=name, value=value):
                changed = json.loads(json.dumps(self.data))
                changed[section][name] = value
                self.assertEqual(self.import_text(json.dumps(changed))["outcome"], "invalid")


if __name__ == "__main__":
    unittest.main()

"""Checks for the Day 7 importer. They run on the bundled samples and temporary copies."""

import json
import tempfile
import unittest
from pathlib import Path

from importer import COUNTS, DAY7, SAMPLES, capture_state, import_run, read_summary

EMPTY, FRAMED = DAY7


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


class Day7Tests(unittest.TestCase):
    def test_complete_captures_are_told_apart(self):
        empty, framed = (import_run(SAMPLES, entry) for entry in DAY7)
        self.assertEqual((empty["run_id"], framed["run_id"]), ("sync-a", "sync-a-v2"))
        self.assertTrue(empty["complete"] and framed["complete"])
        self.assertEqual((empty["capture_state"], framed["capture_state"]), ("empty", "framed"))
        self.assertEqual((framed["counts"]["raw_bytes"], framed["counts"]["frames"]), (39745, 828))

    def test_empty_capture_claims_no_evidence_it_lacks(self):
        empty = import_run(SAMPLES, EMPTY)
        self.assertEqual(empty["counts"]["frames"], 0)
        self.assertIsNone(empty["boot_id"])
        self.assertIsNone(empty["raw"])


class ReadingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / FRAMED["summary"]
        self.path.parent.mkdir(parents=True)
        self.data = json.loads((SAMPLES / FRAMED["summary"]).read_text(encoding="utf-8"))

    def import_text(self, text):
        self.path.write_text(text, encoding="utf-8")
        return import_run(self.root, FRAMED)

    def test_measured_zero_stays_zero(self):
        counts = read_summary(SAMPLES / EMPTY["summary"])["counts"]
        self.assertEqual(counts, dict.fromkeys(COUNTS, 0))

    def test_omitted_count_becomes_none(self):
        del self.data["counts"]["frames"]
        self.path.write_text(json.dumps(self.data), encoding="utf-8")
        counts = read_summary(self.path)["counts"]
        self.assertIsNone(counts["frames"])
        self.assertEqual(counts["raw_bytes"], 39745)

    def test_missing_summary_is_not_an_empty_capture(self):
        run = import_run(self.root, EMPTY)
        self.assertEqual(run["outcome"], "missing")
        self.assertTrue({"counts", "capture_state", "complete"}.isdisjoint(run))

    def test_unusable_text_is_invalid(self):
        for text in ("", "{", "[]", '{"variant": "A", "first": {}, "reopen": {}}'):
            with self.subTest(text=text):
                run = self.import_text(text)
                self.assertEqual(run["outcome"], "invalid")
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

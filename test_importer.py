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

from importer import (EVIDENCE, SAMPLES, add_evidence, capture_state, describe, import_all,
                      import_run, read_documents)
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
        self.assertEqual(self.value("day9/a-reopen", "capture", "frames"), 15)
        self.assertEqual(self.value("day9/a-reopen", "boot", "reads"), 105)

    def test_the_bytes_fill_in_what_the_source_never_counted(self):
        place = "capture", "missing_seq"
        stated = import_run(SAMPLES, RUNS["day9/a-reopen"])["record"]
        self.assertNotIn(place, stated["counts"])
        self.assertNotIn("sequence", stated)
        self.assertEqual(self.records["day9/a-reopen"]["counts"][place],
                         {"value": 0, "role": "raw", "pointer": "decoded.missing_seq"})

    def test_every_count_is_found_at_the_place_it_names(self):
        evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"))
        for key, record in self.records.items():
            for (scope, name), count in record["counts"].items():
                file = record["files"][count["role"]]
                if count["role"] == "raw":
                    document = file | {"decoded": evidence[key]["counts"]}
                else:
                    document = json.loads((SAMPLES / file["path"]).read_text(encoding="utf-8"))
                found = reduce(lambda part, step: part[int(step) if step.isdigit() else step],
                               count["pointer"].split("."), document)
                self.assertEqual(found, count["value"], (key, scope, name))

    def test_a_source_group_is_one_board_boot(self):
        boots, groups = defaultdict(set), defaultdict(set)
        for record in self.records.values():
            if record["boot_id"] is not None:
                boots[record["source_group"]].add(record["boot_id"])
                groups[record["boot_id"]].add(record["source_group"])
        self.assertEqual(len(boots), 8)  # Only the empty capture leaves its boot unknown.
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


class EvidenceTests(unittest.TestCase):
    """What decode.py found must fit what the source states, or the capture is refused."""

    def test_evidence_that_does_not_fit_is_refused(self):
        framed, long = "day7/sync-a-v2", "day11/03-b-52hz"
        for run_key, change, reason in [
            (framed, lambda all, one: all.pop(framed), "run decode.py first"),
            (framed, lambda all, one: one.update(raw_sha256="0" * 64), "a different raw file"),
            (framed, lambda all, one: one["sequence"].clear(), "do not add up"),
            (framed, lambda all, one: one["errors"].clear(), "do not add up"),
            (framed, lambda all, one: one["counts"].update(missing_seq=5),
             "the source states 0 for missing_seq, but its bytes give 5"),
            (long, lambda all, one: one["counts"].update(bad_crc=1), "0 for bad_crc"),
            (long, lambda all, one: one["sequence"][0].update(boot_id=1), "different board boots"),
        ]:
            with self.subTest(run=run_key, reason=reason):
                evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"))
                change(evidence, evidence[run_key])
                result = import_run(SAMPLES, RUNS[run_key], evidence)
                self.assertEqual(result["outcome"], "invalid")
                self.assertIn(reason, result["reason"])

    def long_run(self):
        run_key = "day11/03-b-52hz"
        evidence = json.loads(EVIDENCE.read_text(encoding="utf-8"))[run_key]
        return import_run(SAMPLES, RUNS[run_key])["record"], evidence

    def test_repeats_are_added_to_the_delivered_frames(self):
        record, decoded = self.long_run()
        record["counts"]["window", "duplicates"]["value"] = 1
        with self.assertRaisesRegex(ValueError, "99466 for frames, but its bytes give 99465"):
            add_evidence(record, decoded)
        decoded["counts"]["frames"] += 1
        decoded["sequence"].append(decoded["sequence"][0] | {"first_seq": 183664})
        self.assertEqual(add_evidence(record, decoded)["sequence"], decoded["sequence"])

    def test_a_filled_in_count_takes_the_place_of_the_unknown_one(self):
        record, decoded = self.long_run()
        record["counts"]["window", "missing_seq"]["value"] = None
        counts = add_evidence(record, decoded)["counts"]
        self.assertEqual(counts["window", "missing_seq"],
                         {"value": 0, "role": "raw", "pointer": "decoded.missing_seq"})
        self.assertNotIn(("capture", "missing_seq"), counts)

    def test_an_unknown_number_of_frames_stays_unknown(self):
        record, decoded = self.long_run()
        for name in ("duplicates", "delivered"):
            record["counts"]["window", name]["value"] = None
            counts = add_evidence(record, decoded)["counts"]
            self.assertIsNone(counts["window", name]["value"])

    def test_a_connection_without_frames_keeps_the_boot_of_its_replies(self):
        record, decoded = self.long_run()
        record["counts"]["window", "delivered"]["value"] = decoded["counts"]["frames"] = 0
        decoded["sequence"].clear()
        self.assertEqual(add_evidence(record, decoded)["boot_id"], record["boot_id"])

    def test_the_empty_capture_needs_no_evidence(self):
        record = import_run(SAMPLES, RUNS["day7/sync-a"], {})["record"]
        self.assertEqual((record["sequence"], record["errors"]), ([], []))


class EvidenceFileTests(unittest.TestCase):
    def test_a_file_that_cannot_be_read_is_named(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "evidence.json"
            for content, reason in ((None, "does not exist"), ("{", "is not valid JSON"),
                                    ("[]", "does not hold a JSON object")):
                if content is not None:
                    path.write_text(content, encoding="utf-8")
                with self.subTest(reason), self.assertRaisesRegex(
                        ValueError, f"{path.parent.name}/evidence.json {reason}"):
                    import_all(evidence=path)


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

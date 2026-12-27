"""Checks for the decoding step. They build their own bytes, so no archive is needed."""

import hashlib
import io
import json
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import sensorbench
from decode import decode, main, to_segments
from importer import import_all
from manifest import register_file, to_csv
from synthetic import STEP, damaged, frame, record, stream

LATE = [42, 43, 45, 45, 44, 46, 47]  # Case A. The skipped 44 arrives fifth.
NEVER = [42, 43, 45, 45, 43, 46, 47]  # Case B. The fifth arrival repeats 43 instead.


class SegmentTests(unittest.TestCase):
    """Each segment is (position of its first arrival, first number, last number)."""

    def check(self, numbers, *expected):
        self.assertEqual([tuple(part) for part in to_segments(numbers)], list(expected))

    def test_consecutive_numbers_form_one_segment(self):
        self.check([42, 43, 44], (1, 42, 44))

    def test_a_gap_starts_a_new_segment(self):
        self.check([42, 43, 45, 46], (1, 42, 43), (3, 45, 46))

    def test_a_repeat_is_kept(self):
        self.check([42, 42, 43], (1, 42, 42), (2, 42, 43))

    def test_a_late_number_stays_where_it_arrived(self):
        self.check(LATE, (1, 42, 43), (3, 45, 45), (4, 45, 45), (5, 44, 44), (6, 46, 47))

    def test_a_number_that_never_arrived_is_not_filled_in(self):
        self.check(NEVER, (1, 42, 43), (3, 45, 45), (4, 45, 45), (5, 43, 43), (6, 46, 47))

    def test_one_frame_is_a_segment_of_its_own(self):
        self.check([941], (1, 941, 941))

    def test_no_frames_give_no_segments(self):
        self.check([])

    def test_every_arrival_can_be_restored(self):
        draw = random.Random(6)
        for length in range(200):
            numbers = [draw.randrange(6) for _ in range(length % 12)]
            segments = to_segments(numbers)
            restored = [number for _, first, last in segments for number in range(first, last + 1)]
            with self.subTest(numbers=numbers):
                self.assertEqual(restored, numbers)
                breaks = sum(after != before + 1 for before, after in zip(numbers, numbers[1:]))
                self.assertEqual(len(segments), breaks + bool(numbers))  # No needless split.


class DecodeTests(unittest.TestCase):
    def rows(self, found, table, *names):
        return [tuple(row[name] for name in names) for row in found[table]]

    def test_the_order_of_arrival_survives(self):
        found = decode(stream(LATE))
        self.assertEqual(self.rows(found, "sequence", "position", "first_seq", "last_seq", "event"),
                         [(1, 42, 43, "start"), (3, 45, 45, "gap:1"), (4, 45, 45, "duplicate"),
                          (5, 44, 44, "late"), (6, 46, 47, "next")])
        self.assertEqual(found["counts"], {"frames": 7, "missing_seq": 1, "excluded": 4,
                                           "bad_crc": 0, "unparsed_bytes": 0})

    def test_only_the_numbers_tell_a_late_frame_from_a_repeat(self):
        late, never = decode(stream(LATE)), decode(stream(NEVER))
        self.assertEqual(late["counts"], never["counts"])
        self.assertEqual(*(self.rows(found, "sequence", "event") for found in (late, never)))
        self.assertNotEqual(late["sequence"], never["sequence"])

    def test_each_segment_keeps_its_place_in_bytes_and_time(self):
        found = decode(b"\x00" * 5 + stream([10, 11, 12, 20]))
        self.assertEqual(self.rows(found, "sequence", "offset", "start_us", "end_us"),
                         [(5, 10 * STEP, 12 * STEP), (5 + 3 * 48, 20 * STEP, 20 * STEP)])

    def test_a_restart_begins_a_new_segment_even_if_the_numbers_go_on(self):
        found = decode(frame(42) + frame(43, boot=8) + frame(44, boot=8))
        self.assertEqual(self.rows(found, "sequence", "position", "boot_id", "first_seq",
                                   "last_seq", "event"),
                         [(1, 7, 42, 42, "start"), (2, 8, 43, 44, "restart")])
        self.assertEqual((found["counts"]["missing_seq"], found["counts"]["excluded"]), (0, 1))

    def test_one_byte_at_the_end_is_not_a_lost_frame(self):
        found = decode(stream([941, 942, 943]) + b"\xA5")
        self.assertEqual(found["errors"], [
            {"offset": 144, "size": 1, "after": 3, "reason": "incomplete", "preview": "A5"}])
        self.assertEqual(found["counts"], {"frames": 3, "missing_seq": 0, "excluded": 0,
                                           "bad_crc": 0, "unparsed_bytes": 1})

    def test_bytes_that_are_not_a_frame_are_located(self):
        good, zeros = frame(1), " ".join(["00"] * 8)
        for name, raw, expected in [
            ("the end of a frame comes first", frame(0)[13:] + good, [(0, 35, "no_header")]),
            ("noise between two frames", good + bytes(100) + frame(2), [(48, 100, "no_header")]),
            ("one damaged frame", damaged(0) + good, [(0, 48, "bad_crc")]),
            ("two damaged frames", good + damaged(2) + damaged(3),
             [(48, 48, "bad_crc"), (96, 48, "bad_crc")]),
            ("a frame that breaks off", good[:31] + frame(2), [(0, 31, "bad_crc")]),
            ("noise before a damaged frame", bytes(4) + damaged(0) + good,
             [(0, 4, "no_header"), (4, 48, "bad_crc")]),
            ("noise after a damaged and a good frame", damaged(0) + good + bytes(4),
             [(0, 48, "bad_crc"), (96, 4, "no_header")]),
            ("no frame at all", good[:31], [(0, 31, "incomplete")]),
            ("nothing", b"", []),
        ]:
            with self.subTest(name):
                found = decode(raw)
                self.assertEqual(self.rows(found, "errors", "offset", "size", "reason"), expected)
                self.assertEqual(found["counts"]["unparsed_bytes"], sum(row[1] for row in expected))
                self.assertEqual(found["counts"]["bad_crc"],
                                 sum(row[2] == "bad_crc" for row in expected))
        self.assertEqual(decode(good + bytes(100))["errors"][0]["preview"], zeros)

    def test_an_error_is_tied_to_the_order_of_arrival(self):
        # The damaged frame lies between arrivals 10 and 11, right where number 50 was skipped.
        found = decode(stream(range(40, 50)) + damaged(50) + stream(range(51, 60)))
        self.assertEqual(self.rows(found, "errors", "offset", "after"), [(480, 10)])
        self.assertEqual(self.rows(found, "sequence", "position", "first_seq"), [(1, 40), (11, 51)])
        # A reply in between moves the bytes, but not the arrivals.
        found = decode(frame(1) + record(3, bytes(40)) + bytes(5) + frame(2), replies=True)
        self.assertEqual(self.rows(found, "errors", "offset", "after"), [(96, 1)])

    def test_a_window_keeps_its_start_and_drops_its_end(self):
        found = decode(stream([1, 2, 3, 4, 5]) + b"\xA5", (2 * STEP, 4 * STEP))
        names = "position", "offset", "first_seq", "last_seq"
        self.assertEqual(self.rows(found, "sequence", *names), [(1, 48, 2, 3)])
        self.assertEqual(found["counts"]["frames"], 2)
        self.assertEqual(len(found["errors"]), 1)  # Errors have no board time of their own.

    def test_a_reply_is_only_expected_where_the_board_sends_them(self):
        raw = frame(1) + record(3, bytes(40)) + frame(2)
        self.assertEqual(decode(raw, replies=True)["errors"], [])
        self.assertEqual(self.rows(decode(raw), "errors", "offset", "size", "reason"),
                         [(48, 48, "bad_header")])

    def test_a_clock_that_runs_backwards_is_refused(self):
        with self.assertRaisesRegex(ValueError, "clock_discontinuity at byte 48"):
            decode(frame(1, at=STEP) + frame(2, at=STEP - 1))


class ArchiveTests(unittest.TestCase):
    """The way from a raw file to the record of a capture, with a tiny archive made up here."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.raw, self.evidence = self.root / "raw.bin", self.root / "evidence.json"
        self.raw.write_bytes(stream([1, 2, 4]) + b"\xA5")
        (self.root / "summary.json").write_text(json.dumps({
            "source": {"kind": "serial"}, "protocol": "UART v1", "run_id": "test", "complete": True,
            "counts": {"raw_bytes": 145, "frames": 3, "bad_header": 0, "bad_crc": 0,
                       "incomplete": 1, "eligible": 1, "excluded": 1, "missing_seq": 1}}),
                                               encoding="utf-8")
        self.manifest = self.root / "manifest.csv"
        self.manifest.write_text(to_csv([
            {"run_key": "day7/test", "source_group": "day7/test", "split": "development",
             "role": role} | register_file(self.root, path, None)
            for role, path in (("summary", "summary.json"), ("raw", "raw.bin"))]),
                                 encoding="utf-8")

    def command(self):
        with redirect_stdout(io.StringIO()) as output:
            code = main(["--root", str(self.root), "--manifest", str(self.manifest),
                         "--output", str(self.evidence)])
        return code, output.getvalue()

    def test_the_evidence_reaches_the_record(self):
        code, output = self.command()
        self.assertEqual(code, 0, output)
        self.assertIn("1 captures decoded: 2 segments of consecutive numbers, 1 ranges", output)
        self.raw.unlink()  # Later steps must do without the raw file.
        result, = import_all(self.root, self.manifest, self.evidence)
        self.assertEqual(result["outcome"], "imported", result)
        found = result["record"]
        self.assertEqual([(part["position"], part["first_seq"], part["last_seq"])
                          for part in found["sequence"]], [(1, 1, 2), (3, 4, 4)])
        self.assertEqual([(part["offset"], part["preview"]) for part in found["errors"]],
                         [(144, "A5")])
        self.assertEqual(found["boot_id"], 7)  # Only the frames name it.

    def test_decoding_again_changes_nothing(self):
        self.command()
        before = self.evidence.read_bytes()
        self.assertEqual(self.command()[0], 0)
        self.assertEqual(self.evidence.read_bytes(), before)

    def test_different_evidence_is_never_overwritten(self):
        self.evidence.write_text("{}", encoding="utf-8")
        code, output = self.command()
        self.assertEqual(code, 1)
        self.assertIn("Conflict", output)
        self.assertEqual(self.evidence.read_text(encoding="utf-8"), "{}")

    def test_a_changed_or_missing_raw_file_is_refused(self):
        self.raw.write_bytes(b"changed")
        for reason in ("raw.bin: File SHA-256", "raw.bin does not exist"):
            with self.subTest(reason=reason):
                code, output = self.command()
                self.assertEqual(code, 1)
                self.assertIn(reason, output)
                self.assertFalse(self.evidence.exists())
            self.raw.unlink(missing_ok=True)


class CopyTests(unittest.TestCase):
    def test_the_decoder_is_an_unchanged_copy(self):
        for name, sha256 in {
            "decoder.py": "d9a67ecb002891fb9bfc37bda6d13adac6136b3c2b41111f3376a772f9e74f11",
            "timing.py": "f960e44fd4a19abeae81a89f33d56176386e8b55f1e37a6a103e1843f8d6c9b6",
        }.items():
            with self.subTest(file=name):
                file = Path(sensorbench.__file__).with_name(name)
                self.assertEqual(hashlib.sha256(file.read_bytes()).hexdigest(), sha256)


if __name__ == "__main__":
    unittest.main()

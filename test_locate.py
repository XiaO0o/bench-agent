"""Checks that each place of an answer leads to the right bytes or counts."""

import unittest

from cases import MADE_UP, as_run, visible
from findings import look_up
from importer import import_all
from locate import holds_only_frames, locate, offset_of, skipped_by
from sensorbench.decoder import FRAME_SIZE, Decoder
from synthetic import frame, record, stream

RUNS = {result["run_key"]: result["record"] for result in import_all()
        if result["record"]["split"] == "development"}


class OffsetTests(unittest.TestCase):
    def check(self, raw, expected):
        """Compare the byte of some arrivals in a made-up stream."""
        run = as_run(raw)
        found = {arrival: offset_of(arrival, run["sequence"], run["errors"])
                 for arrival in expected}
        self.assertEqual(found, expected)

    def test_frames_that_follow_each_other(self):
        self.check(stream(range(100, 110)), {1: 0, 2: 48, 10: 432})

    def test_a_later_stretch_begins_at_its_own_byte(self):
        # 42 43 | 45 | 45 | 44 | 46 47
        self.check(MADE_UP["A"][1], {2: 48, 3: 96, 5: 192, 6: 240, 7: 288})

    def test_leftover_bytes_move_the_frames_after_them(self):
        # 800 to 804, 20 bytes of noise, 805 to 811. The numbers go on, so this is one stretch.
        self.check(MADE_UP["O"][1], {5: 192, 6: 260, 12: 548})
        # The first frame, 20 bytes of noise, and the frames that follow it.
        self.check(stream([5]) + bytes(range(16, 36)) + stream([6, 7]), {1: 0, 2: 68, 3: 116})

    def test_leftover_bytes_before_a_stretch_do_not_count_again(self):
        self.check(bytes(30) + stream(range(5)), {1: 30, 3: 126})
        # 40 to 49, a damaged frame, 51 to 59
        self.check(MADE_UP["M"][1], {10: 432, 11: 528, 12: 576})

    def test_a_frame_that_never_arrived_has_no_byte(self):
        self.check(MADE_UP["A"][1], {0: None, 8: None})
        self.assertIsNone(offset_of(1, [], []))

    def test_the_bytes_found_there_hold_the_right_frame(self):
        for case, (_, raw) in MADE_UP.items():
            run = as_run(raw)
            shown, found, expected = visible(run), {}, {}
            for arrival in range(1, run["counts"]["capture", "frames"]["value"] + 1):
                start = offset_of(arrival, run["sequence"], run["errors"])
                data = b"" if start is None else raw[start:start + FRAME_SIZE]
                found[arrival] = [f"number {getattr(item, 'seq', 'unknown')}"
                                  for item in Decoder().feed(data)]
                expected[arrival] = [look_up(f"arrival {arrival}", shown)]
            self.assertEqual(found, expected, f"case {case}")


class LocateTests(unittest.TestCase):
    def test_each_kind_of_place(self):
        made_up = {case: as_run(raw) for case, (_, raw) in MADE_UP.items()}
        for run, place, expected in (
                (made_up["A"], "arrival 1", "raw: bytes 0 to 47"),
                (made_up["A"], "arrival 5", "raw: bytes 192 to 239"),
                (made_up["A"], "arrival 8", "that many frames never arrived"),
                (made_up["B"], "number 44", "skipped by arrival 3, raw: byte 96"),
                (made_up["B"], "number 43", "no frame skipped it"),
                (made_up["O"], "byte 240", "raw: bytes 240 to 259"),
                (made_up["O"], "byte 241", "no leftover bytes start there"),
                (made_up["P"], "count frames", "raw: decoded.frames"),
                (made_up["P"], "count apples", "no source has it"),
                (RUNS["day7/sync-a-v2"], "byte 39744", "raw: byte 39744"),
                (RUNS["day7/sync-a-v2"], "arrival 828", "raw: bytes 39696 to 39743"),
                (RUNS["day7/sync-a-v2"], "count unparsed_bytes", "raw_bytes - 48 * frames"),
                (RUNS["day11/03-b-52hz"], "count frames", "summary: metrics.delivered")):
            with self.subTest(place=place):
                self.assertEqual(locate(place, run), expected)

    def test_a_number_was_skipped_where_a_higher_one_came_first(self):
        # 610 611 | 615 616 | 613 | 617 618, and a restart after 121
        for case, expected in (
                ("J", {609: [], 611: [], 612: [3], 613: [3], 614: [3], 615: [], 616: [], 619: []}),
                ("L", {3: [], 50: [], 121: [], 122: []})):
            run = as_run(MADE_UP[case][1])
            found = {number: [part["position"] for part in skipped_by(number, run["sequence"])]
                     for number in expected}
            with self.subTest(case=case):
                self.assertEqual(found, expected)

    def test_other_records_make_the_byte_a_lower_limit(self):
        reply = record(2, bytes(40))
        raw = stream([1, 2]) + reply + stream([3])
        run = as_run(stream([1, 2, 3]))
        run["counts"]["capture", "raw_bytes"]["value"] = len(raw)
        self.assertFalse(holds_only_frames(run))
        self.assertEqual(locate("arrival 3", run),
                         "raw: byte 96 or later, because other records can lie before it")
        self.assertEqual(raw.index(frame(3)), 96 + FRAME_SIZE)

    def test_which_captures_hold_nothing_but_frames(self):
        self.assertEqual([key for key, run in RUNS.items() if holds_only_frames(run)],
                         ["day7/sync-a", "day7/sync-a-v2"])
        for name in ("raw_bytes", "frames"):
            unknown = as_run(stream([1, 2]))
            unknown["counts"]["capture", name]["value"] = None
            self.assertFalse(holds_only_frames(unknown))


if __name__ == "__main__":
    unittest.main()

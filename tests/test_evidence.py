"""Checks for what a rule or a model may see. They read development captures only."""

import unittest
from copy import deepcopy

from evidence import PLACES, errors, sequence, visible_counts
from importer import import_all
from rules import CHECKS

RUNS = {result["run_key"]: result["record"] for result in import_all()
        if result["record"]["split"] == "development"}


class VisibleCountsTests(unittest.TestCase):
    def values(self, run):
        return {name: entry["value"] for name, entry in visible_counts(run).items()}

    def test_every_source_gets_the_same_names(self):
        for key, run in RUNS.items():
            with self.subTest(run=key):
                self.assertEqual(list(visible_counts(run)), ["raw_bytes", "frames", *CHECKS])

    def test_no_source_states_a_number_twice(self):
        for key, run in RUNS.items():
            for name, keys in PLACES.items():
                with self.subTest(run=key, name=name):
                    self.assertLessEqual(sum(place in run["counts"] for place in keys), 1)

    def test_the_last_byte_of_the_second_capture_is_left_over(self):
        seen = visible_counts(RUNS["day7/sync-a-v2"])
        self.assertEqual(seen["unparsed_bytes"]["value"], 39745 - 48 * 828)
        self.assertEqual(seen["unparsed_bytes"]["place"], "raw_bytes - 48 * frames")

    def test_noise_between_frames_is_left_over(self):
        # The recorder skips such bytes, so all of its own error counts stay 0.
        run = deepcopy(RUNS["day7/sync-a-v2"])
        run["counts"]["capture", "raw_bytes"]["value"] = 48 * 828 + 100
        run["counts"]["capture", "incomplete"]["value"] = 0
        self.assertEqual(self.values(run)["unparsed_bytes"], 100)

    def test_leftover_bytes_stay_unknown_without_a_byte_count(self):
        run = deepcopy(RUNS["day7/sync-a-v2"])
        run["counts"]["capture", "raw_bytes"]["value"] = None
        self.assertIsNone(self.values(run)["unparsed_bytes"])

    def test_replies_are_not_mistaken_for_leftover_bytes(self):
        # 3504 bytes hold 61 frames and 12 replies, so nothing is left.
        self.assertEqual(self.values(RUNS["day9/a-first"]),
                         {"raw_bytes": 3504, "frames": 61} | dict.fromkeys(CHECKS, 0))

    def test_a_check_that_nobody_made_is_unknown(self):
        run = deepcopy(RUNS["day9/a-first"])
        del run["counts"]["capture", "bad_crc"]
        self.assertIsNone(self.values(run)["bad_crc"])
        self.assertEqual(visible_counts(run)["bad_crc"]["place"], "not stated by the source")

    def test_each_number_keeps_its_scope_and_place(self):
        seen = visible_counts(RUNS["day11/03-b-52hz"])
        self.assertEqual({name: (entry["value"], entry["scope"], entry["place"])
                          for name, entry in seen.items()}, {
            "raw_bytes": (4791744, "capture", "raw: size_bytes"),
            "frames": (99465, "window", "summary: metrics.delivered"),
            "missing_seq": (0, "window", "summary: metrics.missing_seq"),
            "excluded": (0, "window", "summary: metrics.excluded"),
            "bad_crc": (0, "session", "summary: session_bad_crc"),
            "unparsed_bytes": (0, "session", "summary: session_unparsed_bytes")})


class QueryTests(unittest.TestCase):
    def test_the_second_capture_has_one_segment_and_one_byte_left(self):
        run = RUNS["day7/sync-a-v2"]
        self.assertEqual(sequence(run), [{"boot": 1, "position": 1, "first": 941, "last": 1768}])
        self.assertEqual(errors(run), [{"offset": 39744, "size": 1, "after": 828,
                                        "reason": "incomplete", "preview": "A5"}])

    def test_the_empty_capture_has_neither(self):
        self.assertEqual((sequence(RUNS["day7/sync-a"]), errors(RUNS["day7/sync-a"])), ([], []))

    def test_each_reconnection_opens_with_the_rest_of_a_frame(self):
        for run_key in ("day9/a-reopen", "day9/b-reopen"):
            with self.subTest(run=run_key):
                run = RUNS[run_key]
                stated = run["counts"]["capture", "prefix_bytes"]["value"]
                self.assertEqual([(part["offset"], part["size"], part["after"])
                                  for part in errors(run)], [(0, stated, 0)])
                self.assertLess(stated, 48)

    def test_a_long_capture_stays_short(self):
        self.assertEqual(sequence(RUNS["day11/03-b-52hz"]),
                         [{"boot": 1, "position": 1, "first": 84200, "last": 183664}])

    def test_every_source_gets_the_same_format(self):
        for key, run in RUNS.items():
            with self.subTest(run=key):
                for part in sequence(run):
                    self.assertEqual(list(part), ["boot", "position", "first", "last"])
                for part in errors(run):
                    self.assertEqual(list(part), ["offset", "size", "after", "reason", "preview"])

    def test_a_restart_is_visible_but_not_the_board(self):
        part = {"position": 1, "first_seq": 0, "last_seq": 0}
        run = {"sequence": [part | {"boot_id": boot_id} for boot_id in (900, 900, 800)]}
        self.assertEqual([part["boot"] for part in sequence(run)], [1, 1, 2])

    def test_a_policy_cannot_edit_the_evidence(self):
        run = deepcopy(RUNS["day7/sync-a-v2"])
        for query in (sequence, errors):
            query(run)[0].clear()
            query(run).clear()
        self.assertEqual(run, RUNS["day7/sync-a-v2"])


if __name__ == "__main__":
    unittest.main()

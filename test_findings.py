"""Checks for the form of an answer and for looking up the places it names."""

import unittest

from cases import CASES
from findings import CAUSES, FINDINGS, LIMITS, NEEDED, check_form, look_up
from importer import read_object

SEEN = read_object(CASES)


class FormTests(unittest.TestCase):
    def test_every_finding_states_what_it_leaves_open(self):
        self.assertEqual(list(LIMITS), list(FINDINGS))
        self.assertEqual(list(NEEDED), list(FINDINGS))
        self.assertFalse(CAUSES.keys() & FINDINGS)

    def test_an_answer_with_places_is_accepted(self):
        for claims in ({"late": ["arrival 5"], "missing": ["number 612", "number 614"]},
                       {"damaged": ["byte 480", "arrival 11"]}, {"no_bytes": ["count raw_bytes"]},
                       {}):  # Not enough evidence.
            with self.subTest(claims=claims):
                check_form(claims)

    def test_naming_a_cause_is_wrong_but_not_malformed(self):
        # The evaluation has to count these, so they must get through.
        check_form({"hardware_fault": ["number 44"]})

    def test_anything_else_is_refused_with_a_reason(self):
        for claims, reason in ((["late"], "is not an answer"), (None, "is not an answer"),
                               ({"lost": ["number 44"]}, "'lost' is not one of clean, late"),
                               ({"late": "arrival 5"}, "late needs a list"),
                               ({"late": []}, "late needs a list"),
                               ({"late": {"arrival 5": 1}}, "late needs a list"),
                               ({"late": [5]}, "late needs a list"),
                               ({"late": ["arrival five"]}, "late needs a list"),
                               ({"late": ["arrival 5 "]}, "late needs a list"),
                               ({"late": ["arrival 5", "arrival 5"]}, "late needs a list")):
            with self.subTest(claims=claims), self.assertRaisesRegex(ValueError, reason):
                check_form(claims)


class LookUpTests(unittest.TestCase):
    def test_each_place_gives_what_the_evidence_says_there(self):
        for case, place, expected in (
                ("A", "arrival 1", "number 42"), ("A", "arrival 2", "number 43"),
                ("A", "arrival 5", "number 44"), ("A", "arrival 7", "number 47"),
                ("A", "arrival 8", None), ("A", "arrival 0", None),
                ("A", "number 44", "arrival 5"), ("A", "number 45", "arrival 3, arrival 4"),
                ("B", "number 44", "in no valid frame"), ("L", "arrival 5", "number 0"),
                ("M", "byte 480", "48 bytes, bad_crc"), ("M", "byte 481", None),
                ("D", "byte 39744", "1 byte, incomplete"),
                ("C", "count raw_bytes", 0), ("C", "count pages", None)):
            with self.subTest(case=case, place=place):
                self.assertEqual(look_up(place, SEEN[case]), expected)

    def test_a_place_that_was_never_looked_up_is_unknown(self):
        seen = {"summary": SEEN["M"]["summary"]}
        for place in ("arrival 11", "number 50", "byte 480"):
            with self.subTest(place):
                self.assertIsNone(look_up(place, seen))
        self.assertEqual(look_up("count frames", seen), 19)


if __name__ == "__main__":
    unittest.main()

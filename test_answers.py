"""Checks for the answer key. Each place must exist and show what its claim says."""

import io
import json
import unittest
from contextlib import redirect_stdout

from answers import load_answers, main, needed_tools
from cases import CASES
from keycheck import CLEAN, Facts, problems

SEEN = json.loads(CASES.read_text(encoding="utf-8"))
KEY = load_answers()
TRAP = "This is only here to fill the sentence."


class AnswerTests(unittest.TestCase):
    def test_every_answer_fits_its_evidence(self):
        self.assertEqual(list(KEY), list(SEEN))
        for name, answer in KEY.items():
            with self.subTest(case=name):
                if found := problems(SEEN[name], answer):
                    self.fail(f"{name}: {' '.join(found)}")


class ObjectionTests(unittest.TestCase):
    """The check above is worth something only if it turns down a wrong answer."""

    def test_a_place_that_shows_something_else_is_turned_down(self):
        for name, claim, place, reason in [
            ("A", "missing", "number 44", "did arrive, as arrival 5"),
            ("A", "late", "arrival 4", "is number 45"),
            ("A", "late", "arrival 8", "has 7 arrivals"),
            ("B", "late", "arrival 5", "is number 43"),
            ("B", "missing", "number 45", "was not skipped"),
            ("B", "repeated", "number 43", "only show a missing number"),
            ("C", "clean", "count missing_seq", None),
            ("C", "clean", "count frames", "is 0"),
            ("C", "no_frame", "count raw_bytes", "is 0"),
            ("D", "damaged", "byte 39744", "has 1 bytes, incomplete"),
            ("D", "cut_off", "byte 39743", "is not where"),
            ("H", "restarted", "arrival 6", "is number 202"),
            ("M", "missing", "number 50", "has a damaged frame in its place"),
            ("M", "stray_bytes", "byte 480", "has 48 bytes, bad_crc"),
            ("M", "cut_off", "byte 480", "has 48 bytes, bad_crc"),
            ("O", "cut_off", "byte 240", "has 20 bytes, no_header"),
            ("P", "cut_off", "byte 0", "has 480 bytes, no_header"),
            ("O", "damaged", "byte 240", "has 20 bytes, no_header"),
            ("O", "damaged", "arrival 6", "is number 805"),
            ("P", "no_bytes", "count raw_bytes", "is 480"),
            ("P", "clean", "arrival", "is not a place"),
        ]:
            with self.subTest(case=name, claim=claim, place=place):
                found = Facts(SEEN[name]).objection(claim, place)
                self.assertIn(reason, found) if reason else self.assertIsNone(found)

    def test_a_finding_that_is_left_out_is_named(self):
        for name, claims, left in [
            ("A", {"late": ["arrival 5"]}, ["arrival 4, number 45"]),
            ("B", {"repeated": ["arrival 4", "arrival 5"]}, ["number 44, skipped at arrival 3"]),
            ("D", {"clean": ["count frames"]}, ["byte 39744"]),
            ("G", {}, ["nothing is wrong, and no claim says so"]),
            ("J", {"missing": ["number 612", "number 614"]}, ["number 613, skipped at arrival 3"]),
            ("P", {"stray_bytes": ["byte 0"]}, ["no valid frame arrived"]),
        ]:
            with self.subTest(case=name):
                self.assertEqual(Facts(SEEN[name]).unexplained(claims), left)

    def test_a_wrong_answer_is_turned_down_with_a_reason(self):
        clean = [f"count {name}" for name in CLEAN]
        for name, claims, reason in [
            ("A", {}, "has no claims yet"),
            ("A", {"late": ["arrival 5"], "hardware_fault": ["arrival 4"]}, "names a cause"),
            ("A", {"late": ["arrival 5"], "again": ["arrival 4"]}, "again is not one of clean, "),
            ("A", {"late": "arrival 5", "repeated": ["arrival 4"]}, "late needs a list of places"),
            ("A", {"late": [], "repeated": ["arrival 4"]}, "late needs a list of places"),
            ("A", {"late": ["arrival 5"] * 2, "repeated": ["arrival 4"]}, "each of them once"),
            ("E", {"clean": clean[:-1]}, "clean needs count frames and "),
            ("E", {"clean": clean, "no_frame": ["count raw_bytes"]}, "cannot stand next to"),
            ("M", {"damaged": ["byte 480"]}, "damaged needs byte and arrival"),
            ("M", {"damaged": ["arrival 11"]}, "leaves this out: byte 480"),
            ("P", {"no_frame": ["count frames"]}, "no_frame needs count raw_bytes and "),
        ]:
            with self.subTest(case=name, claims=claims):
                found = problems(SEEN[name], {"claims": claims, "trap": TRAP})
                self.assertIn(reason, " ".join(found))

    def test_the_warning_for_people_is_a_full_sentence(self):
        for trap in ("", "Late.", "No full stop at the end of it"):
            answer = {"claims": KEY["A"]["claims"], "trap": trap}
            self.assertEqual(problems(SEEN["A"], answer), ["It needs a full sentence in trap."])
        self.assertEqual(problems(SEEN["A"], {"claims": KEY["A"]["claims"], "trap": TRAP}), [])

    def test_an_answer_in_another_form_is_turned_down(self):
        trap = KEY["A"]["trap"]
        for answer, reason in ((None, "no claims yet"), ("late", "no claims yet"),
                               ({"claims": ["late"], "trap": trap}, "do not have the form"),
                               ({"claims": {"late": "arrival 5"}, "trap": trap}, "needs a list"),
                               ({"claims": {"late": [5]}, "trap": trap}, "needs a list"),
                               ({"claims": {"late": [["x"]]}, "trap": trap}, "needs a list"),
                               ({"claims": KEY["A"]["claims"], "trap": 5}, "full sentence"),
                               ({"claims": KEY["A"]["claims"]}, "full sentence")):
            with self.subTest(answer=answer):
                self.assertIn(reason, " ".join(problems(SEEN["A"], answer)))

    def test_a_damaged_frame_where_nothing_was_skipped_is_not_covered(self):
        case = json.loads(json.dumps(SEEN["M"]))
        case["sequence"][1] |= {"first": 50, "last": 58}
        self.assertIn("is number 50", Facts(case).objection("damaged", "arrival 11"))

    def test_other_bytes_in_a_gap_are_not_a_damaged_frame(self):
        case = json.loads(json.dumps(SEEN["M"]))
        case["errors"][0]["reason"] = "no_header"
        self.assertIn("is number 51", Facts(case).objection("damaged", "arrival 11"))
        self.assertIsNone(Facts(case).objection("missing", "number 50"))

    def test_a_case_that_nobody_can_decide_is_refused(self):
        # Two numbers were skipped, but only one damaged frame lies there.
        case = json.loads(json.dumps(SEEN["M"]))
        case["sequence"][1] |= {"first": 52, "last": 60}
        answer = {"claims": {"damaged": ["byte 480", "arrival 11"]}, "trap": TRAP}
        self.assertIn("Nobody can tell which number is missing", " ".join(problems(case, answer)))
        # A frame that the decoder rejected in two parts is still only one frame.
        whole = case["errors"][0]
        case["errors"] = [whole | {"size": 14}, whole | {"offset": 494, "size": 34}]
        self.assertIn("Nobody can tell which number is missing", " ".join(problems(case, answer)))


class NeedTests(unittest.TestCase):
    def test_the_overview_counts_the_answers(self):
        with redirect_stdout(io.StringIO()) as screen:
            main()
        text = " ".join(screen.getvalue().split())
        self.assertIn("A sequence late: arrival 5; repeated: arrival 4 B", text)
        self.assertIn("C summary only no_bytes: count raw_bytes D", text)
        self.assertIn("4 can be answered from the summary alone.", text)

    def test_the_places_tell_which_tools_are_needed(self):
        self.assertEqual({name: needed_tools(KEY[name]) for name in "ACDM"}, {
            "A": {"sequence"}, "C": set(), "D": {"errors"}, "M": {"sequence", "errors"}})

    def test_equal_summaries_need_a_tool(self):
        names = list(SEEN)
        for index, name in enumerate(names):
            for other in names[index + 1:]:
                if SEEN[name]["summary"] == SEEN[other]["summary"]:
                    with self.subTest(cases=name + other):
                        self.assertNotEqual(KEY[name]["claims"], KEY[other]["claims"])
                        for answer in (KEY[name], KEY[other]):
                            self.assertTrue(needed_tools(answer) or not answer["claims"])


if __name__ == "__main__":
    unittest.main()

"""Checks for the answer key. Each place must exist and show what its claim says."""

import io
import json
import re
import unittest
from collections import defaultdict
from contextlib import redirect_stdout
from functools import cache

from answers import CAUSES, FINDINGS, TOOLS, load_answers, main, needed_tools
from cases import CASES
from sensorbench.decoder import FRAME_SIZE

SEEN = json.loads(CASES.read_text(encoding="utf-8"))
KEY = load_answers()
CLEAN = ["frames", "missing_seq", "excluded", "bad_crc", "unparsed_bytes"]
DAMAGE = ("bad_crc", "bad_header")  # The decoder saw the start of a frame and rejected it.

# One place is not enough for these. For a damaged frame, the bytes show the damage, and the
# order of arrival shows which number was skipped there.
TOGETHER = {"clean": [f"count {name}" for name in CLEAN],
            "no_frame": ["count raw_bytes", "count frames"],
            "damaged": ["byte", "arrival"]}


@cache
def history(name):
    """Walk once through the arrivals of a case. Each number belongs to a board boot.

    Return every arrival in order, the first position of each number, the position at which
    each skipped number was passed over, and what each position shows.
    """
    order, first, skipped, shows, highest = [], {}, {}, defaultdict(set), {}
    for part in SEEN[name]["sequence"]:
        boot = part["boot"]
        for number in range(part["first"], part["last"] + 1):
            position = len(order) + 1
            if order and order[-1][0] != boot:
                shows[position].add("restarted")
            if (boot, number) in first:
                shows[position].add("repeated")
            elif (boot, number) in skipped:
                shows[position].add("late")
            for passed in range(highest.get(boot, number) + 1, number):
                skipped[boot, passed] = position
            highest[boot] = max(number, highest.get(boot, number))
            first.setdefault((boot, number), position)
            order.append((boot, number))
    for part in SEEN[name]["errors"]:
        if part["reason"] in DAMAGE and part["after"] + 1 in skipped.values():
            shows[part["after"] + 1].add("damaged")
    return order, first, skipped, dict(shows)


def count_objection(name, claim, count):
    if count not in SEEN[name]["summary"]:
        return "is not one of the counts"
    value = SEEN[name]["summary"][count]
    fits = {"clean": count in CLEAN and (value > 0) == (count == "frames"),
            "no_bytes": count == "raw_bytes" and value == 0,
            "no_frame": count in ("raw_bytes", "frames") and (value > 0) == (count == "raw_bytes")}
    return None if fits.get(claim) else f"is {value}, which does not show this"


def arrival_objection(name, claim, position):
    order, _, _, shows = history(name)
    if not 1 <= position <= len(order):
        return f"does not exist, the recording has {len(order)} arrivals"
    if claim in shows.get(position, ()):
        return None
    return f"is number {order[position - 1][1]}, which does not show this"


def number_objection(name, claim, number):
    _, first, skipped, shows = history(name)
    if claim != "missing":
        return "can only show a missing number"
    boot = next((boot for boot, passed in skipped if passed == number), None)
    if boot is None:
        return "was not skipped"
    if (boot, number) in first:
        return f"did arrive, as arrival {first[boot, number]}"
    position = skipped[boot, number]
    if "damaged" in shows.get(position, ()):
        return f"has a damaged frame in its place, right before arrival {position}"
    return None


def byte_objection(name, claim, offset):
    errors, arrivals = SEEN[name]["errors"], len(history(name)[0])
    part = next((part for part in errors if part["offset"] == offset), None)
    if part is None:
        return "is not where a range of unreadable bytes starts"
    together = sum(near["size"] for near in errors if near["after"] == part["after"])
    at_an_end = part["after"] in (0, arrivals) and together < FRAME_SIZE
    fits = {"damaged": part["reason"] in DAMAGE and not at_an_end,
            "cut_off": at_an_end,
            "stray_bytes": part["reason"] == "no_header" and 0 < part["after"] < arrivals}
    return None if fits.get(claim) else f"has {part['size']} bytes, {part['reason']}"


def objection(name, claim, place):
    """Return why a place does not show what the claim says, or None if it does."""
    kind, _, value = str(place).partition(" ")
    if kind not in TOOLS or (kind == "count") == value.isdigit():
        return "is not a place such as 'arrival 5', 'number 44', 'byte 480' or 'count frames'"
    if kind == "count":
        return count_objection(name, claim, value)
    check = {"arrival": arrival_objection, "number": number_objection, "byte": byte_objection}
    return check[kind](name, claim, int(value))


def unexplained(name, claims):
    """List what the evidence shows and no claim points to."""
    order, first, skipped, shows = history(name)
    places = {place for found in claims.values() for place in found}
    left = [f"number {number}, skipped at arrival {position}"
            for (boot, number), position in skipped.items()
            if not places & {f"number {number}", f"arrival {first.get((boot, number), position)}"}]
    left += [f"arrival {position}, number {order[position - 1][1]}"
             for position, found in shows.items()
             if found & {"repeated", "restarted"} and f"arrival {position}" not in places]
    if order:
        left += [f"byte {part['offset']}" for part in SEEN[name]["errors"]
                 if f"byte {part['offset']}" not in places]
    elif not {"no_bytes", "no_frame"} & set(claims):
        left.append("no valid frame arrived")
    return left or ([] if claims else ["nothing is wrong, and no claim says so"])


class AnswerTests(unittest.TestCase):
    def test_every_case_has_an_answer(self):
        self.assertEqual(list(KEY), list(SEEN))
        for name, answer in KEY.items():
            with self.subTest(case=name):
                if not answer["claims"]:
                    self.fail(f"{name} has no claims yet.")
                if not re.fullmatch(r"\S.{20,}\.", answer["trap"]):
                    self.fail(f"{name} needs a full sentence in trap.")

    def test_every_claim_is_a_known_finding(self):
        for name, answer in KEY.items():
            for claim in answer["claims"]:
                with self.subTest(case=name, claim=claim):
                    if claim in CAUSES:
                        self.fail(f"{name}: {claim} names a cause, which no evidence here shows.")
                    if claim not in FINDINGS:
                        self.fail(f"{name}: {claim} is not one of {', '.join(FINDINGS)}.")

    def test_every_place_shows_what_its_claim_says(self):
        for name, answer in KEY.items():
            for claim, places in answer["claims"].items():
                with self.subTest(case=name, claim=claim):
                    if not places or not isinstance(places, list):
                        self.fail(f"{name}: {claim} needs a list of places.")
                    reasons = [f"{claim} cannot use {place}. It {reason}." for place in places
                               if (reason := objection(name, claim, place))]
                    if reasons:
                        self.fail(f"{name}: {' '.join(reasons)}")

    def test_nothing_in_the_evidence_is_left_out(self):
        for name, answer in KEY.items():
            with self.subTest(case=name):
                # Say nothing about a case that nobody has judged yet.
                if answer["claims"] and (left := unexplained(name, answer["claims"])):
                    self.fail(f"{name} leaves this out: {'; '.join(left)}.")

    def test_some_findings_rest_on_more_than_one_place(self):
        for name, answer in KEY.items():
            for claim, needed in TOGETHER.items():
                with self.subTest(case=name, claim=claim):
                    places = answer["claims"].get(claim)
                    if places and any(not any(str(place).startswith(start) for place in places)
                                      for start in needed):
                        self.fail(f"{name}: {claim} needs {' and '.join(needed)}.")

    def test_a_clean_capture_has_no_other_claim(self):
        for name, answer in KEY.items():
            with self.subTest(case=name):
                if "clean" in answer["claims"]:
                    self.assertEqual(list(answer["claims"]), ["clean"])


class ObjectionTests(unittest.TestCase):
    """The checks above are worth something only if they turn down a wrong answer."""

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
            ("O", "damaged", "byte 240", "has 20 bytes, no_header"),
            ("O", "damaged", "arrival 6", "is number 805"),
            ("P", "no_bytes", "count raw_bytes", "is 480"),
            ("P", "clean", "arrival", "is not a place"),
        ]:
            with self.subTest(case=name, claim=claim, place=place):
                found = objection(name, claim, place)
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
                self.assertEqual(unexplained(name, claims), left)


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

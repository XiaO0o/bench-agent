"""Checks for the picture. Every bar has to be as long as its number says."""

import re
import unittest
from xml.etree import ElementTree

from chart import BLUE, GAP, NAMES, ORANGE, PANEL, draw


def method(name="any", planned=16, right=16, needed=14, extra=0, dollars=0.0):
    return {"name": name, "about": "In a few words", "planned": planned, "right": right,
            "needed": needed, "extra": extra, "dollars": dollars}


def read(picture):
    """Return the texts with their places, and the bars as (panel, row, from, width, colour)."""
    root = ElementTree.fromstring(picture)
    parts = {name: list(root.iter(f"{{http://www.w3.org/2000/svg}}{name}"))
             for name in ("text", "path")}
    texts = [(part.text, float(part.get("x")), float(part.get("y"))) for part in parts["text"]]
    bars = []
    for part in parts["path"]:
        if part.get("fill"):
            x, y, straight, r = map(float, re.match(
                r"M([\d.]+) ([\d.]+)h([\d.]+)q([\d.]+) ", part.get("d")).groups())
            panel, start = divmod(round(x, 1) - NAMES, PANEL + GAP)
            bars.append((int(panel), int((y - 96) // 46), round(start, 1), round(straight + r, 1),
                         part.get("fill")))
    return texts, bars


class ChartTests(unittest.TestCase):
    def test_every_bar_is_as_long_as_its_number(self):
        texts, bars = read(draw("Any", [
            method(right=16, needed=14, dollars=0), method(right=4, needed=0, dollars=0.25),
            method(right=8, needed=7, dollars=1)]))
        self.assertEqual(bars, [
            (0, 0, 0, PANEL, BLUE), (0, 1, 0, PANEL / 4, BLUE), (0, 2, 0, PANEL / 2, BLUE),
            (1, 0, 0, PANEL, BLUE), (1, 2, 0, PANEL / 2, BLUE),
            (2, 1, 0, PANEL / 4, BLUE), (2, 2, 0, PANEL, BLUE)])
        words = [text for text, _, _ in texts]
        for heading, numbers in (("Right answers, of 16", ["16", "4", "8"]),
                                 ("Queries", ["14", "0", "7"]),
                                 ("Cost in US dollars", ["0", "0.25", "1.00"])):
            start = words.index(heading) + 1
            self.assertEqual(words[start:start + 3], numbers)

    def test_queries_that_were_not_needed_have_their_own_part(self):
        texts, bars = read(draw("Any", [method(needed=15, extra=5), method(needed=10)]))
        self.assertEqual([bar for bar in bars if bar[0] == 1], [
            (1, 0, 0, PANEL * 0.75 - 2, BLUE), (1, 0, PANEL * 0.75, PANEL / 4, ORANGE),
            (1, 1, 0, PANEL / 2, BLUE)])
        self.assertLessEqual({"15", "5", "10", "needed", "not needed"},
                             {text for text, *_ in texts})

    def test_a_number_that_would_not_fit_is_left_out(self):
        texts, _ = read(draw("Any", [method(needed=31, extra=1)]))
        words = [text for text, *_ in texts]
        self.assertIn("31", words)
        self.assertNotIn("1", words)

    def test_a_method_that_never_ran_has_no_bar_and_no_number(self):
        texts, bars = read(draw("Any", [
            method(), method(name="later", right=None, needed=0, dollars=0)]))
        self.assertEqual({row for _, row, *_ in bars}, {0})
        self.assertEqual([text for text, _, y in texts if y > 96 + 46],
                         ["In a few words", "later", "not tested"])

    def test_without_any_query_or_cost_it_still_works(self):
        _, bars = read(draw("Any", [method(right=0, needed=0)]))
        self.assertEqual(bars, [])

    def test_names_cannot_break_the_file(self):
        texts, _ = read(draw("5 < 6 & 7", [method(name="<a> & \"b\"")]))
        self.assertLessEqual({"5 < 6 & 7", '<a> & "b"'}, {text for text, *_ in texts})

    def test_everything_lies_inside_the_picture(self):
        picture = draw("Any", [method(dollars=0.5), method(right=None), method(extra=9)])
        width, height = map(int, re.search(r'viewBox="0 0 (\d+) (\d+)"', picture).groups())
        texts, _ = read(picture)
        self.assertTrue(all(0 < x < width - 30 and 0 < y < height for _, x, y in texts))


if __name__ == "__main__":
    unittest.main()

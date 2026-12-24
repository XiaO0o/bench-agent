"""Checks that every way to fail is acted out, and that a wrong ending does not go unnoticed."""

import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from agent import FAILURES
from simulator import DRILLS, main, replay


class SimulatorTests(unittest.TestCase):
    def run_main(self):
        with redirect_stdout(io.StringIO()) as screen:
            code = main()
        return code, " ".join(screen.getvalue().split())

    def test_every_way_to_end_is_acted_out(self):
        self.assertEqual({expected for *_, expected in DRILLS}, {"answered", *FAILURES})

    def test_every_run_ends_as_it_should(self):
        code, text = self.run_main()
        self.assertEqual(code, 0, text)
        self.assertIn(f"{len(DRILLS)} of {len(DRILLS)} runs ended as they should.", text)
        self.assertIn("asks twice sequence repeated_query it returned 'sequence'", text)
        self.assertIn("never answers sequence + errors no_answer it used all 2 decisions", text)

    def test_a_wrong_ending_is_reported(self):
        drills = [("asks twice", replay("sequence", "sequence"), {}, "answered")]
        with patch("simulator.DRILLS", drills):
            code, text = self.run_main()
        self.assertEqual(code, 1)
        self.assertIn("repeated_query should have ended as answered. it returned", text)
        self.assertIn("0 of 1 runs ended as they should.", text)

    def test_nothing_runs_if_the_cases_are_not_the_frozen_ones(self):
        with patch("simulator.load_cases", side_effect=ValueError("A is not frozen")):
            self.assertEqual(self.run_main(), (1, "Nothing was run: A is not frozen"))


if __name__ == "__main__":
    unittest.main()

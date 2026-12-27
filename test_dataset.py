"""Checks for the frozen dataset: no shared source, no leak, and no change that goes unnoticed."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import dataset
from dataset import SIDES, leaks, look_alikes, main, shared_groups
from synthetic import stream


def row(case, group, split):
    return {"case": case, "split": split, "kind": "hardware", "group": group, "source": "x"}


class SharedGroupTests(unittest.TestCase):
    """No source may be used both for tuning and for the final evaluation."""

    def check(self, rows, expected):
        found = shared_groups(rows)
        self.assertIsInstance(found, dict, "Return a dict from each shared group to its cases.")
        self.assertEqual({group: sorted(names) for group, names in found.items()}, expected)

    def test_a_group_on_both_sides_is_found(self):
        self.check([row("E", "day9/a", "development"), row("Y", "day9/a", "held_out")],
                   {"day9/a": ["E", "Y"]})

    def test_two_cases_on_the_same_side_are_fine(self):
        self.check([row("A", "twins", "development"), row("B", "twins", "development"),
                    row("Y", "others", "held_out"), row("Z", "others", "held_out")], {})

    def test_the_cases_need_not_be_neighbours(self):
        self.check([row("Y", "day9/a", "held_out"), row("F", "day9/b", "development"),
                    row("Z", "day8/x", "held_out"), row("E", "day9/a", "development")],
                   {"day9/a": ["E", "Y"]})

    def test_every_case_of_a_shared_group_is_named(self):
        self.check([row("A", "twins", "development"), row("B", "twins", "development"),
                    row("Y", "twins", "held_out")], {"twins": ["A", "B", "Y"]})

    def test_all_shared_groups_are_found(self):
        self.check([row("A", "one", "development"), row("B", "two", "development"),
                    row("C", "three", "development"), row("Y", "two", "held_out"),
                    row("Z", "one", "held_out")], {"one": ["A", "Z"], "two": ["B", "Y"]})

    def test_no_cases_give_an_empty_dict(self):
        self.check([], {})


class FrozenTests(unittest.TestCase):
    """Each test works on copies, so the frozen files are never touched."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.replace("DATASET", self.copy(dataset.DATASET, "dataset.json"))
        sides = {}
        for split, (recorded, made_up, cases, answers) in SIDES.items():
            sides[split] = (dict(recorded), dict(made_up), self.copy(cases, f"{split}-cases.json"),
                            self.copy(answers, f"{split}-answers.json"))
        self.replace("SIDES", sides)
        self.sides = sides

    def replace(self, name, value):
        patcher = patch.object(dataset, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def copy(self, path, name):
        target = self.folder / name
        target.write_bytes(path.read_bytes())
        return target

    def edit(self, split, place, change):
        """Change the case file (place 2) or the answer file (place 3) of one side."""
        self.edit_file(self.sides[split][place], change)

    def edit_file(self, path, change):
        content = json.loads(path.read_text(encoding="utf-8"))
        change(content)
        path.write_text(json.dumps(content), encoding="utf-8")

    def run_main(self, *words):
        with redirect_stdout(io.StringIO()) as screen:
            code = main(list(words))
        return code, " ".join(screen.getvalue().split())

    def assert_refused(self, *reasons):
        code, text = self.run_main()
        self.assertEqual(code, 1, text)
        for reason in reasons:
            self.assertIn(reason, text)

    def test_the_frozen_version_is_fair_and_unchanged(self):
        code, text = self.run_main()
        self.assertEqual(code, 0, text)
        self.assertIn("Dataset version 1, rebuilt from a new database with 23 runs", text)
        self.assertIn("development 16 cases: 5 recorded in 5 board boots, 11 made up from 10 temp",
                      text)
        self.assertIn("held_out 8 cases: 4 recorded in 4 board boots, 4 made up from 4 templates",
                      text)

    def test_every_board_boot_supplies_one_case(self):
        rows = json.loads(dataset.DATASET.read_text(encoding="utf-8"))["cases"]
        boots = [case["group"] for case in rows if case["kind"] != "synthetic"]
        self.assertEqual((len(rows), len(boots), len(set(boots))), (24, 9, 9))

    def test_a_changed_answer_is_named(self):
        self.edit("development", 3, lambda key: key["L"].update(trap="Something else is here now."))
        self.assert_refused("case L: its answer changed")

    def test_a_case_that_no_longer_matches_its_source_is_named(self):
        self.edit("development", 2, lambda seen: seen["D"]["summary"].update(frames=829))
        self.assert_refused("case D: the case file does not match its source")
        self.edit("held_out", 2, lambda seen: seen.pop("Q"))
        self.edit("development", 2, lambda seen: seen.update(A=None, Z=seen["B"]))
        self.assert_refused(*(f"case {name}: the case file does not match its source"
                              for name in "ADQZ"))

    def test_an_answer_without_a_case_is_named(self):
        self.edit("development", 3, lambda key: key.update(Z=key["B"]))
        self.assert_refused("case Z: there is an answer but no case")

    def test_an_answer_without_evidence_is_named(self):
        self.edit("development", 3, lambda key: key["A"]["claims"].update(late=["arrival 6"]))
        self.assert_refused("case A: late cannot use arrival 6. It is number 46")
        self.edit("development", 3, lambda key: key.pop("A"))
        self.assert_refused("case A: It has no claims yet")

    def test_a_changed_source_file_is_named(self):
        for name in ("MANIFEST", "EVIDENCE"):
            changed = self.copy(getattr(dataset, name), getattr(dataset, name).name)
            changed.write_bytes(changed.read_bytes() + b"\n")
            with self.subTest(name), patch.object(dataset, name, changed):
                self.assert_refused(f"{changed.name} changed")

    def test_a_template_on_both_sides_is_refused(self):
        template, _ = self.sides["development"][1]["A"]
        self.sides["held_out"][1]["U"] = (template, stream([5, 6, 9]))
        self.assert_refused("group synthetic/skip-and-repeat is on both sides: A, B, U")

    def test_a_renumbered_copy_on_the_other_side_is_refused(self):
        copy = stream(number + 900 for number in [42, 43, 45, 45, 44, 46, 47])
        self.sides["held_out"][1]["U"] = ("U", copy)
        self.assert_refused("cases A and U look the same apart from their numbering")

    def test_a_question_that_tells_too_much_is_refused(self):
        _, key = dataset.load_side("development")
        for question, secret in (("Is the hardware fine?", "hardware"),
                                 ("Is this day9/a-first?", "day9/a-first"),
                                 ("Which frame is late?", "late"),
                                 (f"Hint: {key['E']['trap']}", key["E"]["trap"])):
            with self.subTest(secret), patch("cases.QUESTION", question):
                self.assert_refused(f"case E: a policy can read '{secret}'")

    def test_a_recording_from_the_other_side_is_refused(self):
        self.sides["held_out"][0]["Q"] = "day9/a-reopen"
        self.assert_refused("case Q is for held_out, but day9/a-reopen is development")

    def test_a_capture_that_cannot_be_imported_is_named(self):
        # No case uses this one. A missing capture is still a different dataset.
        results = [{"run_key": "day9/a-reopen", "outcome": "invalid", "reason": "wrong hash"}
                   if result["run_key"] == "day9/a-reopen" else result
                   for result in dataset.import_all()]
        with patch.object(dataset, "import_all", return_value=results):
            self.assert_refused("cannot be checked: day9/a-reopen is invalid: wrong hash")

    def test_a_file_that_cannot_be_read_is_named(self):
        for path in [dataset.DATASET, *self.sides["development"][2:], *self.sides["held_out"][2:]]:
            kept = path.read_bytes()
            for content, reason in ((b"{", "is not valid JSON"), (b"\xff", "is not valid JSON"),
                                    (b"[]", "does not hold a JSON object")):
                with self.subTest(file=path.name, content=content):
                    path.write_bytes(content)
                    self.assert_refused(f"{path.name} {reason}")
            path.unlink()
            with self.subTest(file=path.name, content=None):
                self.assert_refused(f"{path.name} does not exist")
            path.write_bytes(kept)

    def test_a_changed_list_is_named(self):
        def change(content):
            content["cases"] = [case for case in content["cases"] if case["case"] != "B"]
            content["cases"][0] |= {"group": "another", "note": "x"}
            content["cases"].append(content["cases"][0] | {"case": "Z"})
            content["files"]["other.csv"] = "0"

        self.edit_file(dataset.DATASET, change)
        self.assert_refused("case A: its group changed", "case A: its note changed",
                            "case B is new", "case Z is gone", "other.csv changed")

    def test_a_list_edited_by_hand_is_refused(self):
        kept = dataset.DATASET.read_bytes()
        for reason, change in (
                ("was edited by hand", lambda content: content["cases"].reverse()),
                ("does not have the form", lambda content: content.pop("files")),
                ("does not have the form", lambda content: content["cases"][0].pop("case")),
                ("does not have the form", lambda content: content.update(version="1"))):
            with self.subTest(reason):
                self.edit_file(dataset.DATASET, change)
                self.assert_refused(f"dataset.json {reason}")
                dataset.DATASET.write_bytes(kept)

    def test_a_run_gets_the_frozen_cases(self):
        for split, count in (("development", 16), ("held_out", 8)):
            with self.subTest(split):
                version, seen, key = dataset.load_cases(split)
                self.assertEqual((version, len(seen)), (1, count))
                self.assertEqual(seen.keys(), key.keys())

    def test_a_run_never_gets_other_cases(self):
        def drop(content):
            del content["H"]

        def add(content):
            content["Z"] = content["H"]

        def edit(content):
            content["H"]["question"] = content["H"]["trap"] = "Is a number missing?"

        for place, change, name in ((2, drop, "H"), (2, add, "Z"), (2, edit, "H"),
                                    (3, drop, "H"), (3, add, "Z"), (3, edit, "H")):
            with self.subTest(place=place, change=change.__name__):
                path = self.sides["development"][place]
                before = path.read_bytes()
                self.edit("development", place, change)
                with self.assertRaisesRegex(ValueError, f"frozen as version 1: {name}\\. Run"):
                    dataset.load_cases()
                path.write_bytes(before)
        self.assertEqual(len(dataset.load_cases()[1]), 16)
        # A case that is gone from both files must not make the set smaller without a word.
        self.edit("development", 2, drop)
        self.edit("development", 3, drop)
        with self.assertRaisesRegex(ValueError, "frozen as version 1: H\\. Run"):
            dataset.load_cases()

    def test_a_run_needs_a_frozen_version(self):
        self.edit_file(dataset.DATASET, lambda content: content["cases"].clear())
        self.edit("development", 2, dict.clear)
        self.edit("development", 3, dict.clear)
        with self.assertRaisesRegex(ValueError, "version 1 has no development cases"):
            dataset.load_cases()
        dataset.DATASET.unlink()
        with self.assertRaisesRegex(ValueError, "does not exist yet"):
            dataset.load_cases()

    def test_freezing_twice_changes_nothing(self):
        # Compared as text, because dataset.py leaves the line endings to the system. It has not
        # changed since the final evaluation was frozen, and this is no reason to change it.
        before = dataset.DATASET.read_text(encoding="utf-8")
        self.assertEqual(self.run_main("--freeze")[0], 0)
        self.assertEqual(dataset.DATASET.read_text(encoding="utf-8"), before)
        dataset.DATASET.unlink()
        self.assert_refused("dataset.json does not exist yet")
        self.assertEqual(self.run_main("--freeze")[0], 0)
        self.assertEqual(dataset.DATASET.read_text(encoding="utf-8"), before)

    def test_a_frozen_version_is_followed_and_never_edited(self):
        before = dataset.DATASET.read_bytes()
        self.edit("development", 3, lambda key: key["L"].update(trap="Something else is here now."))
        code, text = self.run_main("--freeze")
        self.assertEqual((code, dataset.DATASET.read_bytes()), (1, before))
        self.assertIn("version 1 stays as it is. Raise VERSION instead", text)
        with patch.object(dataset, "VERSION", 2):
            self.assert_refused("version 1 is frozen, but this is 2")
            self.assertEqual(self.run_main("--freeze")[0], 0)
            self.assertEqual(self.run_main()[0], 0)
        self.assertEqual(json.loads(dataset.DATASET.read_text(encoding="utf-8"))["version"], 2)

    def test_unfair_cases_are_never_frozen(self):
        dataset.DATASET.unlink()
        self.edit("development", 3, lambda key: key["A"]["claims"].pop("late"))
        code, text = self.run_main("--freeze")
        self.assertEqual((code, dataset.DATASET.exists()), (1, False))
        self.assertIn("case A: It leaves this out: number 44", text)


class LookTests(unittest.TestCase):
    def test_a_renumbered_copy_looks_the_same(self):
        seen, _ = dataset.load_side("development")
        copy = json.loads(json.dumps(seen["H"]))
        for part in copy["sequence"]:
            part |= {"first": part["first"] + 700, "last": part["last"] + 700}
        self.assertEqual(look_alikes(seen | {"Z": copy}), [("H", "Z")])
        copy["sequence"][-1]["last"] += 1
        self.assertEqual(look_alikes(seen | {"Z": copy}), [])
        moved = json.loads(json.dumps(seen["O"]))
        self.assertEqual(look_alikes(seen | {"Z": moved}), [("O", "Z")])
        moved["errors"][0] |= {"offset": 96, "after": 2}
        self.assertEqual(look_alikes(seen | {"Z": moved}), [])

    def test_a_secret_is_found_as_a_word_or_a_sentence(self):
        case = {"question": "Is it late. Really?", "summary": {"missing_seq": 1}}
        self.assertEqual(leaks(case, ["late", "missing", "It", "Is it late.", None, ""]),
                         ["late", "Is it late."])


if __name__ == "__main__":
    unittest.main()

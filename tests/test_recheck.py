"""Checks for the second parser. It has to agree with the decoder and notice every difference."""

import ast
import copy
import hashlib
import io
import json
import random
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import cases
import held_out
import recheck
from decode import decode
from synthetic import STEP, damaged, frame, stream


class ParserTests(unittest.TestCase):
    def test_the_checksum_is_the_one_of_the_protocol(self):
        self.assertEqual(recheck.crc16(b"123456789"), 0x29B1)  # The published check value.
        start = bytes.fromhex("A5 5A 01 02 05 00 78 A5 5A 12 01 F7 A0")  # From the protocol.
        self.assertEqual(recheck.crc16(start[2:11]), int.from_bytes(start[11:], "little"))

    def test_it_shares_no_code_with_the_decoder(self):
        code = Path(recheck.__file__).read_text(encoding="utf-8")
        used = [name for node in ast.walk(ast.parse(code))
                for name in ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                             else [node.module] if isinstance(node, ast.ImportFrom) else [])]
        self.assertGreater(len(used), 5)
        self.assertEqual(set(used) - sys.stdlib_module_names, set())
        self.assertNotIn("binascii", used)  # The decoder takes its checksum from there.

    def test_both_agree_on_every_made_up_recording(self):
        streams = {**cases.MADE_UP, **held_out.MADE_UP}
        self.assertEqual(len(streams), 15)
        for name, (_, raw) in streams.items():
            with self.subTest(case=name):
                self.assertEqual(recheck.differences(raw, decode(raw)), [])

    def test_both_agree_on_streams_that_are_damaged_at_random(self):
        chance, compared, faults = random.Random(21), 0, 0
        for number in range(400):
            numbers = sorted(chance.sample(range(100, 130), 20))
            for _ in range(chance.randrange(3)):  # Late and repeated frames.
                numbers.insert(chance.randrange(len(numbers)), chance.choice(numbers))
            raw = bytearray(stream(numbers))
            for _ in range(chance.randrange(4)):
                at, size = chance.randrange(len(raw) - 60), chance.randrange(1, 60)
                change = chance.choice(("flip", "drop", "insert"))
                if change == "flip":
                    raw[at] ^= 1 << chance.randrange(8)
                elif change == "drop":
                    del raw[at:at + size]
                else:
                    raw[at:at] = chance.randbytes(size)
            raw = bytes(raw[chance.randrange(50):len(raw) - chance.randrange(50)])
            window = chance.choice((None, (104 * STEP, 124 * STEP)))  # A frame on each edge.
            try:
                found = decode(raw, window)
            except ValueError:  # The decoder refuses a board clock that runs backwards.
                continue
            compared, faults = compared + 1, faults + len(found["errors"])
            self.assertEqual(recheck.differences(raw, found, window), [], f"stream {number}")
        self.assertGreater(compared, 300)
        self.assertGreater(faults, 300)

    def test_it_notices_every_change(self):
        # The board restarts at the end, and by chance its numbers go on where they stopped.
        raw = stream([1, 2, 4]) + damaged(5) + stream([6]) + frame(7, boot=8) + b"\xA5"
        found = decode(raw)
        self.assertEqual(recheck.differences(raw, found), [])
        changes = [("counts", name) for name in found["counts"]]
        changes += [(kind, place, name) for kind, ignored in (("sequence", {"event"}), (
            "errors", {"reason", "preview"})) for place, part in enumerate(found[kind])
            for name in part.keys() - ignored]
        self.assertGreater(len(changes), 30)
        for *way, name in changes:
            changed = copy.deepcopy(found)
            part = changed
            for step in way:
                part = part[step]
            part[name] += 1
            with self.subTest(changed=(*way, name)):
                self.assertNotEqual(recheck.differences(raw, changed), [])


class CommandTests(unittest.TestCase):
    """The way through the files, with a tiny archive made up here."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.raw = self.root / "rx.bin"
        self.raw.write_bytes(stream([10, 11, 13, 14]))
        (self.root / "summary.json").write_text(
            json.dumps({"start_us": 200_000, "end_us": 260_000}), encoding="utf-8")
        self.sha256 = hashlib.sha256(self.raw.read_bytes()).hexdigest()
        self.found = {"raw_sha256": self.sha256} | decode(
            self.raw.read_bytes(), (200_000, 260_000))

    def command(self, **evidence):
        (self.root / "manifest.csv").write_text(
            "run_key,role,path,sha256\nday10/test,summary,summary.json,1\n"
            f"day10/test,raw,rx.bin,{self.sha256}\nday7/empty,raw,,\n", encoding="utf-8")
        (self.root / "evidence.json").write_text(
            json.dumps({"day10/test": self.found} | evidence), encoding="utf-8")
        with redirect_stdout(io.StringIO()) as output:
            code = recheck.main(["--root", str(self.root),
                                 "--manifest", str(self.root / "manifest.csv"),
                                 "--evidence", str(self.root / "evidence.json")])
        return code, output.getvalue()

    def test_it_reads_each_registered_file(self):
        self.assertEqual(self.found["counts"]["frames"], 2)  # The window leaves out two of four.
        code, output = self.command()
        self.assertEqual(code, 0, output)
        self.assertIn("All 1 raw files say the same as evidence.json: 2 frames, 1 skipped", output)

    def test_it_fails_if_anything_differs(self):
        self.found["counts"]["frames"] = 3
        self.assertIn("day10/test          DIFFERENT: frames\n", self.command()[1])
        self.found["raw_sha256"] = "0" * 64  # The evidence of another file.
        self.assertIn("DIFFERENT: the file is not the one that was decoded", self.command()[1])
        code, output = self.command(another={})
        self.assertEqual(code, 1)
        self.assertIn("another             DIFFERENT: it is not in both", output)
        self.assertIn("2 of 2 raw files differ", output)

    def test_it_fails_if_a_file_has_changed_or_is_missing(self):
        self.raw.write_bytes(b"changed")
        for reason in ("the file is not the one that was decoded", "rx.bin does not exist"):
            code, output = self.command()
            self.assertEqual(code, 1)
            self.assertIn(reason, output)
            self.raw.unlink(missing_ok=True)
        with redirect_stderr(io.StringIO()) as output, self.assertRaises(SystemExit):
            recheck.main(["--root", str(self.root / "nowhere")])  # Not 22 files that "differ".
        self.assertIn("there is no folder", output.getvalue())


if __name__ == "__main__":
    unittest.main()

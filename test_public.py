"""Checks that nothing private is in the files that Git would publish."""

import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).parent
PRIVATE = {
    "a key": r"sk-ant-\w|-----BEGIN [A-Z ]*PRIVATE KEY|\bgh[pousr]_\w{20}|\bAKIA[0-9A-Z]{16}",
    "a mail address": r"[\w.+-]+@[\w-]+\.[a-z]{2,}",
    "the home folder of a person": r"/(Users|home)/\w|\w:\\Users\\\w",
}
# The recordings themselves, local notes and drafts, and everything that a program builds.
STAY_HERE = r"\.(bin|csv\.gz|db|pem|key)$|(^|/)(\.env|CLAUDE\.md|private/|out/|\.venv/)"


def private_parts(text):
    """List what this text holds and nobody else should see."""
    return [f"{what}, line {text.count(chr(10), 0, match.start()) + 1}"
            for what, pattern in PRIVATE.items() for match in re.finditer(pattern, text)]


class PublicTests(unittest.TestCase):
    def test_private_parts_are_found(self):
        name = "someone"  # Put together here, so that this file does not hold any of them.
        for part in ("sk-" + "ant-api03-x1", name + "@" + "example.org", "/Users/" + name,
                     "/home/" + name + "/key", "C:\\Users\\" + name, "gh" + "p_" + "a1" * 18):
            with self.subTest(part):
                self.assertEqual(len(private_parts(f"first line\nsee {part} for more")), 1)
                self.assertIn("line 2", private_parts(f"first line\nsee {part} for more")[0])
        self.assertEqual(private_parts("python3 -B demo.py writes /tmp/x at 10:30"), [])

    @unittest.skipUnless(shutil.which("git") and (HERE / ".git").exists(), "not a Git folder")
    def test_no_file_for_git_holds_anything_private(self):
        settings = {name: value for name, value in os.environ.items() if name[:4] != "GIT_"}
        # Files that are not in Git yet, but would be added, count as well.
        names = subprocess.run(
            ["git", "--no-optional-locks", "ls-files", "-z", "-co", "--exclude-standard"],
            capture_output=True, encoding="utf-8", cwd=HERE, env=settings,
            check=True).stdout.split("\0")
        names = [name for name in names if name and (HERE / name).is_file()]
        self.assertIn("test_public.py", names)
        self.assertEqual([name for name in names if re.search(STAY_HERE, name)], [])
        found = {name: private_parts((HERE / name).read_bytes().decode("utf-8", errors="replace"))
                 for name in names}
        self.assertEqual({name: parts for name, parts in found.items() if parts}, {})


if __name__ == "__main__":
    unittest.main()

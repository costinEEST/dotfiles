"""Test for disk-usage in .zsh/functions.zsh: it finds the skill's script through a link, as install.sh makes.

python3 -I -m unittest discover -s scripts/tests
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

FUNCTIONS = Path(__file__).resolve().parent.parent.parent / ".zsh" / "functions.zsh"
ZSH = shutil.which("zsh")


@unittest.skipUnless(ZSH, "zsh is not installed")
class DiskUsageFunctionTest(unittest.TestCase):
    def test_runs_from_the_linked_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            (home / ".zsh").mkdir()
            (home / ".zsh" / "functions.zsh").symlink_to(FUNCTIONS)
            folder = home / "two words"
            folder.mkdir()
            (folder / "data").write_bytes(b"x" * 5000)
            result = subprocess.run(
                [str(ZSH), "-f", "-c", 'source ~/.zsh/functions.zsh; disk-usage --list "$1"', "zsh", str(folder)],
                env={"HOME": str(home), "PATH": os.environ["PATH"]},
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(str(folder), result.stdout)
        self.assertIn("  data\n", result.stdout)


if __name__ == "__main__":
    unittest.main()

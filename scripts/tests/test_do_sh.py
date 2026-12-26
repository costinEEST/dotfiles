"""Tests for templates/do.sh and the d function, with fake podman and docker commands.

python3 -I -m unittest discover -s scripts/tests
"""

from __future__ import annotations

import os
import pty
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
ZSH = shutil.which("zsh")
FAKE = """#!/bin/sh
printf '%s' "${0##*/}" >> "$LOG"
for arg; do printf ' [%s]' "$arg" >> "$LOG"; done
echo >> "$LOG"
exit "${FAKE_EXIT:-0}"
"""


@unittest.skipUnless(Path("/bin/sh").exists(), "there is no /bin/sh")
class DoShTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.log = self.root / "log"
        self.project = self.root / "my project"
        self.project.mkdir()
        shutil.copy(ROOT / "templates" / "do.sh", self.project)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        # Only the fakes and dirname are on the PATH, so no real engine can run.
        dirname = shutil.which("dirname")
        assert dirname is not None
        (self.bin / "dirname").symlink_to(dirname)
        self.add_engine("podman")
        self.add_engine("docker")

    def add_engine(self, name: str) -> None:
        path = self.bin / name
        path.write_text(FAKE)
        path.chmod(0o755)

    def run_command(self, command: list[str], answer: str = "", **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            command,
            cwd=self.project,
            env={"PATH": str(self.bin), "LOG": str(self.log), "HOME": str(self.root), **env},
            input=answer,
            capture_output=True,
            text=True,
            check=False,
            start_new_session=True,  # no terminal, even when the tests run in one
        )

    def do(self, *args: str, answer: str = "", **env: str) -> subprocess.CompletedProcess[str]:
        return self.run_command(["./do.sh", *args], answer, **env)

    def do_at_terminal(self, *args: str, answer: str) -> int:
        pid, terminal = pty.fork()
        if pid == 0:
            try:
                os.chdir(self.project)
                env = {"PATH": str(self.bin), "LOG": str(self.log), "HOME": str(self.root)}
                os.execve("./do.sh", ["./do.sh", *args], env)
            finally:
                os._exit(127)
        os.write(terminal, answer.encode())
        try:
            while os.read(terminal, 1024):
                pass
        except OSError:  # how Linux reports that the other side closed
            pass
        os.close(terminal)
        return os.WEXITSTATUS(os.waitpid(pid, 0)[1])

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_prefers_podman(self) -> None:
        self.assertEqual(self.do("up").returncode, 0)
        self.assertEqual(self.calls(), ["podman [compose] [up] [-d]"])

    def test_falls_back_to_docker(self) -> None:
        (self.bin / "podman").unlink()
        self.do("down")
        self.assertEqual(self.calls(), ["docker [compose] [down]"])

    def test_engine_variable_wins(self) -> None:
        self.do("logs", "web", ENGINE="docker")
        self.assertEqual(self.calls(), ["docker [compose] [logs] [-f] [web]"])

    def test_arguments_stay_whole(self) -> None:
        self.do("test", "log in", "-u")
        self.assertEqual(self.calls(), ["podman [compose] [exec] [app] [npm] [test] [--] [log in] [-u]"])

    def test_failure_is_passed_on(self) -> None:
        self.assertEqual(self.do("test", FAKE_EXIT="3").returncode, 3)

    def test_reset_needs_a_yes(self) -> None:
        for answer in ("\n", "n\n", "yes\n", "y\x04\x04"):  # the last is y, then Ctrl-D instead of Enter
            self.assertEqual(self.do_at_terminal("reset", answer=answer), 1)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.do_at_terminal("reset", answer="y\n"), 0)
        self.assertEqual(self.calls(), ["podman [compose] [down] [-v]", "podman [compose] [up] [-d] [--build]"])

    def test_reset_refuses_a_piped_yes(self) -> None:
        result = self.do("reset", answer="y\n")
        self.assertEqual(result.returncode, 1)
        self.assertIn("needs a person at a terminal", result.stderr)
        self.assertEqual(self.calls(), [])

    def test_unknown_or_missing_command_fails(self) -> None:
        for args in ((), ("upp",)):
            result = self.do(*args)
            self.assertEqual(result.returncode, 2)
            self.assertIn("Usage:", result.stderr)
        self.assertEqual(self.calls(), [])

    @unittest.skipUnless(ZSH, "zsh is not installed")
    def test_d_runs_the_projects_script(self) -> None:
        functions = ROOT / ".zsh" / "functions.zsh"
        script = 'source "$1"; d test "log in"'
        result = self.run_command([str(ZSH), "-f", "-c", script, "zsh", str(functions)])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), ["podman [compose] [exec] [app] [npm] [test] [--] [log in]"])


if __name__ == "__main__":
    unittest.main()

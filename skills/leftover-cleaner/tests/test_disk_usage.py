"""Tests for disk_usage.py, in temporary folders, with fake ncdu and gdu programs."""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import disk_usage  # noqa: E402

Usage = namedtuple("Usage", "total used free")
POSIX = os.name == "posix"


class DiskUsageTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.top = self.tmp / "top"
        (self.top / "big" / "deep").mkdir(parents=True)
        (self.top / "big" / "deep" / "data").write_bytes(b"x" * 900_000)
        (self.top / "small").mkdir()
        (self.top / "small" / "data").write_bytes(b"x" * 100_000)
        (self.top / "log").write_bytes(b"x" * 400_000)

    def run_main(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = disk_usage.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def total(self) -> int:
        return sum(r[0] for r in disk_usage.measure(str(self.top))[0])

    def deleted_with(self, script: str) -> tuple[int, str, str]:
        """--deleted, with this shell script as lsof."""
        Path(self.fake("lsof", "")).write_text(f"#!/bin/sh\n{script}\n")
        with mock.patch.dict(os.environ, PATH=str(self.tmp / "bin")):
            return self.run_main("--deleted")

    def fake(self, name: str, version: str) -> str:
        """A program that answers --version, and otherwise prints its arguments and exits with 7."""
        folder = self.tmp / "bin"
        folder.mkdir(exist_ok=True)
        exe = folder / name
        exe.write_text(f'#!/bin/sh\n[ "$1" = --version ] && echo "{version}" && exit\necho "$0 $@"\nexit 7\n')
        exe.chmod(0o755)
        return str(exe)

    def test_biggest_first_with_files_and_folders(self) -> None:
        rows, unread = disk_usage.measure(str(self.top))
        self.assertEqual([(n, d) for _s, n, d in rows], [("big", True), ("log", False), ("small", True)])
        self.assertGreaterEqual(rows[0][0], 900_000)
        self.assertEqual(unread, 0)

    @unittest.skipUnless(POSIX, "links need rights on Windows")
    def test_links_are_not_followed(self) -> None:
        before = self.total()
        os.symlink(self.top, self.top / "small" / "loop")
        self.assertLess(self.total() - before, 50_000)

    def test_hard_links_in_different_folders_count_once(self) -> None:
        before = self.total()
        os.link(self.top / "big" / "deep" / "data", self.top / "small" / "same")
        self.assertLess(self.total() - before, 50_000)

    def test_hard_links_count_once_when_the_listing_has_no_identity(self) -> None:
        """As on Windows, where DirEntry.stat() gives 0 for the link count, the disk and the file number."""
        os.link(self.top / "big" / "deep" / "data", self.top / "small" / "same")
        expected = self.total()
        real_scandir = os.scandir

        class Entry:
            def __init__(self, e: os.DirEntry[str]) -> None:
                self.name, self.path, self._e = e.name, e.path, e

            def stat(self, *, follow_symlinks: bool = True) -> os.stat_result:
                values = list(self._e.stat(follow_symlinks=follow_symlinks))
                values[1:4] = [0, 0, 0]  # st_ino, st_dev, st_nlink
                return os.stat_result(values)

        @contextlib.contextmanager
        def scandir(folder: str):
            with real_scandir(folder) as entries:
                yield [Entry(e) for e in entries]

        with mock.patch.object(disk_usage, "WIN", True), mock.patch.object(disk_usage.os, "scandir", scandir):
            self.assertLess(abs(self.total() - expected), 50_000)

    @unittest.skipUnless(POSIX and os.geteuid() != 0, "root reads everything")
    def test_unreadable_folders_are_reported(self) -> None:
        locked = self.top / "small"
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o700)
        self.assertIn("couldn't read 1 folder", self.run_main("--list", str(self.top))[1])

    def test_top_limits_the_list_and_counts_the_rest(self) -> None:
        code, out, _ = self.run_main("--list", "--top", "1", str(self.top))
        self.assertEqual(code, 0)
        self.assertIn("big", out)
        self.assertNotIn("small", out)
        self.assertIn("in 2 more", out)

    def test_more_than_the_disk_holds_is_explained(self) -> None:
        with mock.patch.object(disk_usage.shutil, "disk_usage", return_value=Usage(1000, 500, 500)):
            self.assertIn("share their data", self.run_main("--list", str(self.top))[1])

    def test_missing_folder(self) -> None:
        self.assertEqual(self.run_main("--list", str(self.tmp / "none"))[0], 2)

    def test_mac_root_is_the_data_volume(self) -> None:
        found = mock.patch.object(disk_usage.os.path, "isdir", return_value=True)
        with mock.patch.object(disk_usage, "MAC", True), found:
            self.assertEqual(disk_usage.scan_target("/"), disk_usage.MAC_DATA)
            self.assertEqual(disk_usage.scan_target(str(self.top)), str(self.top))

    @unittest.skipUnless(POSIX, "the fake programs are shell scripts")
    def test_which_program_browses(self) -> None:
        with mock.patch.dict(os.environ, PATH=str(self.tmp / "bin")):
            self.assertIsNone(disk_usage.browser())
            gdu = self.fake("gdu", "du (GNU coreutils) 9.5")
            self.assertIsNone(disk_usage.browser(), "GNU du under the name gdu isn't the disk browser")
            gdu = self.fake("gdu", "Version: v6.0.0")
            self.assertEqual(disk_usage.browser(), [gdu, "--no-cross"])
            with mock.patch.object(disk_usage, "WIN", True):
                self.assertEqual(disk_usage.browser(), [gdu])
            ncdu = self.fake("ncdu", "ncdu 2.9.2")
            self.assertEqual(disk_usage.browser(), [ncdu, "-x"])

    @unittest.skipUnless(POSIX, "needs a pseudo-terminal")
    def test_in_a_terminal_it_opens_ncdu_and_returns_its_status(self) -> None:
        import pty

        ncdu = self.fake("ncdu", "ncdu 2.9.2")
        main_end, terminal = pty.openpty()
        self.addCleanup(os.close, main_end)
        done = subprocess.run(
            [sys.executable, "-I", str(SCRIPTS / "disk_usage.py"), str(self.top)],
            stdin=terminal,
            stdout=terminal,
            env={"PATH": f"{self.tmp / 'bin'}:/usr/bin:/bin"},
            check=False,
            timeout=30,
        )
        shown = os.read(main_end, 4096).decode().strip()  # before closing: macOS then drops what wasn't read
        os.close(terminal)
        self.assertEqual(done.returncode, 7)
        self.assertEqual(shown, f"{ncdu} -x {self.top}")

    def test_lsof_output(self) -> None:
        text = (
            "p10\ncone\nf3\nD0x1\ns50\ni7\nn/tmp/a\nf4\nD0x1\ns50\ni7\nn/tmp/a\n"
            "p11\nctwo words\nf5\nD0x1\ns900\ni8\nn/tmp/b c\nf6\nD0x1\ni9\nn/no-size\n"
        )
        self.assertEqual(
            disk_usage.parse_lsof(text), [(900, "two words", "11", "/tmp/b c"), (50, "one", "10", "/tmp/a")]
        )

    @unittest.skipUnless(POSIX, "the fake lsof is a shell script")
    def test_lsof_finds_nothing(self) -> None:
        for status in (0, 1):
            with self.subTest(status=status):
                code, out, err = self.deleted_with(f"exit {status}")
                self.assertEqual((code, err), (0, ""))
                self.assertIn("0 deleted but still open", out)
                self.assertNotIn("incomplete", out)

    @unittest.skipUnless(POSIX, "the fake lsof is a shell script")
    def test_lsof_fails(self) -> None:
        for script, shown in (
            ("echo 'lsof: no kernel access' >&2; exit 1", "no kernel access"),
            ("exit 3", "status 3"),
            ("kill -9 $$", "signal 9"),
        ):
            with self.subTest(script=script):
                code, out, err = self.deleted_with(script)
                self.assertEqual((code, out), (1, ""))
                self.assertIn(shown, err)
                self.assertIn("error: lsof failed", err)

    @unittest.skipUnless(POSIX, "the fake lsof is a shell script")
    def test_lsof_results_that_may_be_incomplete(self) -> None:
        found = r"printf 'p10\ncone\nf3\nD0x1\ns50\ni7\nn/tmp/a\n'; "
        warning = (
            "echo \"lsof: WARNING: can't stat() tracefs\" >&2; echo '  Output information may be incomplete.' >&2; "
        )
        for script, status, count in (
            (found + warning + "exit 0", 0, "1 deleted"),
            (warning + "exit 1", 0, "0 deleted"),
            (found + "echo 'lsof: gave up' >&2; exit 1", 1, "1 deleted"),
        ):
            with self.subTest(script=script):
                code, out, err = self.deleted_with(script)
                self.assertEqual(code, status)
                self.assertIn(count, out)
                self.assertIn("may be incomplete", out)
                self.assertIn("lsof: ", err)

    @unittest.skipUnless(POSIX and disk_usage.shutil.which("lsof"), "needs lsof")
    def test_finds_a_deleted_open_file(self) -> None:
        with open(self.tmp / "gone", "wb") as f:
            f.write(b"x" * 700_000)
            f.flush()
            os.unlink(f.name)
            self.assertIn(f"(process {os.getpid()})", self.run_main("--deleted", "--top", "100000")[1])


if __name__ == "__main__":
    unittest.main()

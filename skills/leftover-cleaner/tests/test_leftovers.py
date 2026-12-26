"""Tests on a throwaway tree only. Run from the skill folder:

    python3 -I -m unittest discover -s tests -v

The Trash test runs on Linux (the freedesktop Trash, in a temporary home folder). On macOS and Windows it moves a
small test folder to your real Trash, so it runs only when LEFTOVER_TEST_TRASH=1.
"""

from __future__ import annotations

import contextlib
import http.client
import io
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
sys.path.insert(0, str(HERE))

import guard  # noqa: E402
import kinds  # noqa: E402
import leftovers  # noqa: E402
import make_fixture  # noqa: E402
import remove  # noqa: E402
import scanner  # noqa: E402
import server  # noqa: E402

_STATE = tempfile.TemporaryDirectory()


def setUpModule() -> None:
    # Keep test removals out of the user's own log, which `report` reads.
    os.environ["LEFTOVER_CLEANER_STATE"] = _STATE.name


def tearDownModule() -> None:
    os.environ.pop("LEFTOVER_CLEANER_STATE", None)
    _STATE.cleanup()


PROJECT_KINDS = {
    "node_modules",
    "js-build",
    "venv",
    "pycache",
    "rust-target",
    "gradle",
    "cmake-build",
    "pio",
    "doc-library",
    "self-ignoring",
    "dart",
    "dotnet-obj",
    "playwright",
    "elixir",
    "haskell",
    "zig",
}


class ServeOptions(unittest.TestCase):
    def parse(self, *argv: str) -> tuple[dict, str]:
        return leftovers.prefill(leftovers.build_parser().parse_args(["serve", *argv]))

    def test_options_fill_the_form(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            got, err = self.parse("--root", d, "--kind", "venv", "--min-size", "any", "--min-age", "30")
        self.assertEqual(err, "")
        self.assertEqual(got, {"where": "folders", "folders": d, "kinds": ["venv"], "min_size": 0, "min_age": 30})
        self.assertEqual(self.parse(), ({}, ""))

    def in_folder(self, folder: Path, *argv: str) -> tuple[dict, str]:
        cwd = os.getcwd()
        os.chdir(folder)
        try:
            return self.parse(*argv)
        finally:
            os.chdir(cwd)

    def test_relative_paths_reach_the_form_absolute(self) -> None:
        # The form refuses a relative folder, and the server runs in another folder than serve.
        with tempfile.TemporaryDirectory() as d:
            base = guard.norm(d)
            (base / "proj" / "keep").mkdir(parents=True)
            got, err = self.in_folder(base, "--root", "proj", "--skip", "proj/keep", "--kind", "venv")
            self.assertEqual(err, "")
            self.assertEqual(got["folders"], str(base / "proj"))
            self.assertEqual(got["skip"], str(base / "proj" / "keep"))
            opts, errors = server.Session().parse(got)
            self.assertEqual(errors, {})
            assert opts is not None
            self.assertEqual(opts.roots, [base / "proj"])
            self.assertEqual(opts.skip, [base / "proj" / "keep"])

    def test_serve_and_scan_agree_on_a_symlinked_root(self) -> None:
        # alias -> node_modules: Scan judges the name as typed, so serve must hand it that name.
        with tempfile.TemporaryDirectory() as d:
            base = guard.norm(d)
            (base / "node_modules").mkdir()
            try:
                (base / "alias").symlink_to(base / "node_modules", target_is_directory=True)
            except OSError:
                self.skipTest("can't make a symlink here")
            got, err = self.in_folder(base, "--root", "alias")
            self.assertEqual(err, "")
            self.assertEqual(got["folders"], str(base / "alias"))
            opts, errors = server.Session().parse({**got, "kinds": ["venv"]})
            self.assertEqual(errors, {})
            assert opts is not None
            self.assertEqual(opts.roots, [base / "node_modules"])

    def test_dot_dot_after_a_symlink_is_left_for_the_form(self) -> None:
        # alias -> other/child, so alias/.. is other, not the folder serve runs in.
        with tempfile.TemporaryDirectory() as d:
            base = guard.norm(d)
            (base / "other" / "child" / "keep").mkdir(parents=True)
            try:
                (base / "alias").symlink_to(base / "other" / "child", target_is_directory=True)
            except OSError:
                self.skipTest("can't make a symlink here")
            got, err = self.in_folder(base, "--root", "alias/..", "--skip", "alias/../child/keep")
            self.assertEqual(err, "")
            opts, errors = server.Session().parse({**got, "kinds": ["venv"]})
            self.assertEqual(errors, {})
            assert opts is not None
            self.assertEqual(opts.roots, [base / "other"])
            self.assertEqual(opts.skip, [base / "other" / "child" / "keep"])

    def test_blanks_are_judged_as_on_the_form(self) -> None:
        self.assertIn("at least one folder", self.parse("--root", "")[1])
        got, err = self.parse("--skip", " ")
        self.assertEqual(err, "")
        opts, errors = server.Session().parse({**got, "kinds": ["venv"]})
        self.assertEqual(errors, {})
        assert opts is not None
        self.assertEqual(opts.skip, [])

    def test_drive_relative_paths_use_that_drives_folder(self) -> None:
        # Windows rules, checked anywhere: C:foo while in D:\work is foo in drive C:'s current folder.
        import ntpath
        from unittest import mock

        def abspath(p: str) -> str:
            return {"C:": "C:\\Users\\me"}.get(p, p)

        with (
            mock.patch.object(leftovers.os, "path", ntpath),
            mock.patch.object(ntpath, "abspath", abspath),
            mock.patch.object(leftovers.os, "getcwd", lambda: "D:\\work"),
        ):
            self.assertEqual(leftovers._absolute("C:foo"), "C:\\Users\\me\\foo")
            self.assertEqual(leftovers._absolute("foo\\.."), "D:\\work\\foo\\..")
            self.assertEqual(leftovers._absolute("C:\\x"), "C:\\x")
            self.assertEqual(leftovers._absolute("\\\\host\\share\\x"), "\\\\host\\share\\x")

    def test_serve_refuses_what_scan_refuses(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            base = guard.norm(d)
            (base / "node_modules").mkdir()
            self.assertIn("kind of leftover", self.in_folder(base, "--root", "node_modules")[1])
            self.assertIn("No such folder", self.parse("--skip", str(base / "missing"))[1])
        self.assertIn("is a path", self.parse("--pattern", "a/b")[1])

    def test_bad_options_are_refused(self) -> None:
        self.assertIn("unknown kind", self.parse("--kind", "bogus")[1])
        self.assertIn("system folder", self.parse("--root", "/")[1])


class Fixture(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = guard.norm(make_fixture.build(Path(self.tmp.name) / "fx"))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def scan(self, **kw) -> list[scanner.Item]:
        opts = scanner.Options(roots=[self.root], kinds=kw.pop("kinds", PROJECT_KINDS), **kw)
        return scanner.scan(opts)

    def rel(self, items) -> dict[str, str]:
        return {str(Path(i.path).relative_to(self.root)): i.kind for i in items}


class ScanTest(Fixture):
    def test_finds_leftovers_and_nothing_else(self) -> None:
        found = self.rel(self.scan(patterns=["coverage"]))
        self.assertEqual(
            found,
            {
                "web app/node_modules": "node_modules",
                "line\nbreak/node_modules": "node_modules",
                "web app/.next": "js-build",
                "py/.venv": "venv",
                "py/.venv-dev": "venv",
                "flutter app/.dart_tool": "dart",
                "dotnet/obj": "dotnet-obj",
                "e2e/test-results": "playwright",
                "e2e/playwright-report": "playwright",
                "elixir/_build": "elixir",
                "elixir/deps": "elixir",
                "stack/.stack-work": "haskell",
                "cabal/dist-newstyle": "haskell",
                "zig/.zig-cache": "zig",
                "zig/zig-out": "zig",
                "clion/cmake-build-relwithdebinfo": "cmake-build",
                "py/pkg/__pycache__": "pycache",
                "rüst crate/target": "rust-target",
                "watch/build": "cmake-build",
                "paper/.document-reader": "doc-library",
                "paper/.pdf-reader": "doc-library",
                "tool-lib/.mytool": "self-ignoring",
                "project/coverage": "pattern",
            },
        )

    def test_folders_it_cant_read_are_counted(self) -> None:
        locked = self.root / "locked"
        (locked / "inner").mkdir(parents=True)
        os.chmod(locked, 0)
        try:
            if os.access(locked, os.R_OK):
                self.skipTest("this user can read any folder")
            prog = scanner.Progress()
            scanner.scan(scanner.Options(roots=[self.root], kinds=PROJECT_KINDS), prog)
        finally:
            os.chmod(locked, 0o755)
        self.assertEqual(prog.unread_count, 1)
        self.assertTrue(prog.unread[0].startswith(str(locked)), prog.unread)
        self.assertEqual(prog.snapshot()["unread_count"], 1)

    def test_kinds_off_by_default(self) -> None:
        found = self.rel(self.scan(kinds={"dotnet-bin", "pods", "terraform"}))
        self.assertEqual(
            found,
            {
                "dotnet/bin": "dotnet-bin",
                "ios/Pods": "pods",
                "infra/.terraform/providers": "terraform",
                "infra/.terraform/modules": "terraform",
                # not infra-state/.terraform/modules: state was set to be kept in it
            },
        )
        self.assertFalse([k for k in ("dotnet-bin", "pods", "terraform") if kinds.BY_ID[k].default])

    def test_a_project_made_into_a_venv_in_place_is_not_offered(self) -> None:
        import subprocess

        def venv_in(name: str, own: str, text: str) -> Path:
            project = self.root / name
            (project / own).parent.mkdir(parents=True)
            (project / own).write_text(text.replace("VENV", str(project)))
            subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(project)], check=True)
            self.assertTrue((project / "pyvenv.cfg").is_file())
            return project

        venv_in("tools", "README.md", "")  # nothing of yours in bin or lib, but no venv in its name
        venv_in("deploy-venv", "bin/deploy", "#!/bin/sh\necho deploy\n")
        venv_in("header-venv", "include/project.h", "int x;\n")
        venv_in("comment-venv", "bin/run", "#!/bin/sh\n# not VENV/bin/python, but it says so\nmake\n")
        (self.root / "tools" / "README.md").unlink()
        found = self.rel(self.scan())
        for name in ("tools", "deploy-venv", "header-venv", "comment-venv"):
            self.assertNotIn(name, found)
        (self.root / "deploy-venv" / "bin" / "deploy").unlink()  # with only the venv's own files, it is one
        self.assertEqual(self.rel(self.scan()).get("deploy-venv"), "venv")

    def test_venv_scripts_in_the_forms_pip_writes(self) -> None:
        venv = self.root / "py" / "my venv"  # a space: pip writes a /bin/sh line, then an exec line
        (venv / "bin").mkdir(parents=True)
        made = venv / "bin" / "tool"
        made.write_text(f"#!/bin/sh\n'''exec' \"{venv}/bin/python3\" \"$0\" \"$@\"\n' '''\nimport tool\n")
        self.assertTrue(kinds._made_by_the_venv(made, venv))
        made.write_text(f"#!{venv}/bin/python\n")
        self.assertTrue(kinds._made_by_the_venv(made, venv))
        made.write_text(f"#!/usr/bin/env python3\n# {venv}/bin/python\n")  # only a mention
        self.assertFalse(kinds._made_by_the_venv(made, venv))
        made.write_text(f"#!{self.root}/other/bin/python\n")  # another venv's Python
        self.assertFalse(kinds._made_by_the_venv(made, venv))

    def test_recheck_a_venv_found_by_what_it_holds(self) -> None:
        opts = scanner.Options(roots=[self.root], kinds=PROJECT_KINDS)
        item = next(i for i in scanner.scan(opts) if i.path.endswith(".venv-dev"))
        self.assertEqual(remove.recheck(item, opts, []), "")
        (Path(item.path) / "notes.txt").write_text("mine")  # now it holds something of yours
        self.assertIn("no longer looks like", remove.recheck(item, opts, []))

    def test_a_venv_with_a_changed_data_file_or_a_bad_record(self) -> None:
        opts = scanner.Options(roots=[self.root], kinds=PROJECT_KINDS)
        item = next(i for i in scanner.scan(opts) if i.path.endswith(".venv-dev"))
        venv = Path(item.path)
        page = venv / "share" / "man" / "man1" / "ruff.1"
        record = venv / "lib" / "python3.13" / "site-packages" / "ruff-0.1.dist-info" / "RECORD"
        original = page.read_bytes()
        page.write_bytes(original.replace(b"ruff", b"mine"))  # same size, other bytes
        self.assertIn("no longer looks like", remove.recheck(item, opts, []))
        self.assertNotIn("py/.venv-dev", self.rel(self.scan()))
        page.write_bytes(original)
        self.assertEqual(remove.recheck(item, opts, []), "")
        good = record.read_bytes()
        record.write_bytes(good.replace(b",11\n", ",1\u00b2\n".encode()))  # a size int() can't read
        self.assertIn("no longer looks like", remove.recheck(item, opts, []))
        record.write_bytes(good)
        record.write_bytes(record.read_bytes() + b"\xff\xfe not utf-8\n")  # a RECORD that can't be read
        self.assertIn("no longer looks like", remove.recheck(item, opts, []))
        self.assertNotIn("py/.venv-dev", self.rel(self.scan()))
        for mode in ("trash", "permanent"):
            self.assertEqual(remove.remove(item, mode, opts, [])[0], "refused")
        self.assertTrue(page.is_file())

    def test_a_file_of_yours_in_a_venvs_share_folder(self) -> None:
        opts = scanner.Options(roots=[self.root], kinds=PROJECT_KINDS)
        item = next(i for i in scanner.scan(opts) if i.path.endswith(".venv-dev"))  # its share/ is all recorded
        (Path(item.path) / "share" / "customer-data.csv").write_text("a,b\n")  # after the scan
        self.assertIn("no longer looks like", remove.recheck(item, opts, []))
        for mode in ("trash", "permanent"):
            self.assertEqual(remove.remove(item, mode, opts, [])[0], "refused")
        self.assertNotIn("py/.venv-dev", self.rel(self.scan()))
        self.assertTrue((Path(item.path) / "share" / "customer-data.csv").is_file())

    def test_sizes_count_nested_once_and_hard_links_once(self) -> None:
        items = {i.kind + ":" + Path(i.path).parent.name: i for i in self.scan()}
        nm = items["node_modules:web app"]
        self.assertGreaterEqual(nm.size or 0, 2_500_000)  # outer and nested node_modules together
        self.assertLess(nm.size or 0, 2_700_000)  # the link to the home folder isn't followed
        target = items["rust-target:rüst crate"]
        self.assertLess(target.size or 0, 3_200_000)  # one 3 MB file with two names

    @contextlib.contextmanager
    def windows_listing(self, junctions: set[str]):
        """Makes the scanner see what Windows shows: listings with no disk, file number or link count, and
        these symlinks as junctions, which Python calls folders."""
        from types import SimpleNamespace
        from unittest import mock

        real_scandir = os.scandir

        class Entry:
            def __init__(self, e: os.DirEntry[str]) -> None:
                self.name, self.path, self._e = e.name, e.path, e
                self.junction = e.path in junctions
                self.is_symlink = lambda: not self.junction and e.is_symlink()

            def is_dir(self, *, follow_symlinks: bool = True) -> bool:
                return self.junction or self._e.is_dir(follow_symlinks=follow_symlinks)

            def is_file(self, *, follow_symlinks: bool = True) -> bool:
                return not self.junction and self._e.is_file(follow_symlinks=follow_symlinks)

            def stat(self, *, follow_symlinks: bool = True) -> SimpleNamespace:
                st = self._e.stat(follow_symlinks=follow_symlinks)
                return SimpleNamespace(
                    st_mode=stat.S_IFDIR | 0o755 if self.junction else st.st_mode,
                    st_reparse_tag=0xA0000003 if self.junction else 0,
                    st_size=st.st_size,
                    st_mtime=st.st_mtime,
                    st_dev=0,
                    st_ino=0,
                    st_nlink=0,
                )

        class Listing(list):
            def __enter__(self):
                return self

            def __exit__(self, *_exc: object) -> None:
                pass

        def scandir(folder):
            with real_scandir(folder) as entries:
                return Listing(Entry(e) for e in entries)

        with mock.patch.object(scanner, "WIN", True), mock.patch.object(scanner.os, "scandir", scandir):
            yield

    def two_projects(self, top: Path) -> None:
        """Two projects whose node_modules share a 5 MB file by a hard link, as pnpm makes."""
        for name in ("one", "two"):
            (top / name / "node_modules" / "lib").mkdir(parents=True)
            (top / name / "package.json").write_text("{}", encoding="utf-8")
        shared = top / "one" / "node_modules" / "lib" / "shared"
        shared.write_bytes(b"x" * 5_000_000)
        os.link(shared, top / "one" / "node_modules" / "again")
        os.link(shared, top / "two" / "node_modules" / "lib" / "shared")

    def test_windows_hard_links_count_once(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            top = guard.norm(d)
            self.two_projects(top)
            with self.windows_listing(set()):
                items = scanner.scan(scanner.Options(roots=[top], kinds={"node_modules"}))
        self.assertEqual(len(items), 2)
        self.assertLess(sum(i.size or 0 for i in items), 5_500_000)
        for i in items:
            self.assertTrue(5_000_000 <= i.whole < 5_500_000, i.whole)

    @unittest.skipIf(os.name == "nt", "symlinks stand in for junctions")
    def test_windows_junctions_are_neither_followed_nor_found(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            root, outside = guard.norm(d) / "root", guard.norm(d) / "outside"
            self.two_projects(outside)
            (root / "app" / "node_modules").mkdir(parents=True)
            (root / "app" / "package.json").write_text("{}", encoding="utf-8")
            (root / "lib").mkdir()
            (root / "lib" / "package.json").write_text("{}", encoding="utf-8")
            junctions = {
                root / "elsewhere": outside,  # leads to leftovers outside the root
                root / "lib" / "node_modules": outside / "one" / "node_modules",  # named like a leftover
                root / "app" / "node_modules" / "linked": outside,  # inside a leftover
            }
            for link, target in junctions.items():
                link.symlink_to(target, target_is_directory=True)
            opts = scanner.Options(roots=[root], kinds={"node_modules"}, patterns=["elsewhere", "shared"])
            with self.windows_listing({str(p) for p in junctions}):
                items = scanner.scan(opts)
        self.assertEqual([i.path for i in items], [str(root / "app" / "node_modules")])
        self.assertLess(items[0].size or 0, 100_000)
        self.assertEqual(items[0].files, 0)

    def test_minimum_size_and_age(self) -> None:
        big = self.rel(self.scan(min_size=1_000_000))
        self.assertEqual(set(big), {"web app/node_modules", "py/.venv", "rüst crate/target", "watch/build"})
        self.assertEqual(self.scan(min_age_days=30), [])  # everything was just made

    def test_patterns_never_match_git_folders(self) -> None:
        found = self.rel(self.scan(kinds=set(), patterns=[".git", "*"]))
        self.assertFalse([p for p in found if ".git" in Path(p).parts or ".app" in p])

    def test_scan_skips_bind_mounts(self) -> None:
        from unittest import mock

        real = os.path.realpath(self.root)
        table = [real + "/web app/node_modules", real + "/py"]  # what Linux's mount table would list
        with mock.patch.object(scanner, "mount_points", lambda: table):
            found = self.rel(self.scan())
        self.assertNotIn("web app/node_modules", found)  # the mount itself is no leftover
        self.assertFalse([p for p in found if p.startswith("py/")])  # nor a place to look
        self.assertIn("web app/.next", found)

    def test_skip_folders(self) -> None:
        found = self.rel(self.scan(skip=[self.root / "py"]))
        self.assertFalse([p for p in found if p.startswith("py/")])

    def test_a_skipped_leftover_is_not_found(self) -> None:
        found = self.rel(self.scan(skip=[self.root / "web app" / "node_modules"]))
        self.assertNotIn("web app/node_modules", found)
        self.assertIn("web app/.next", found)

    def test_a_leftover_holding_a_skipped_folder_is_left_out(self) -> None:
        kept = self.root / "web app" / "node_modules" / "left-pad"
        prog = scanner.Progress()
        opts = scanner.Options(roots=[self.root], kinds=PROJECT_KINDS, skip=[kept])
        found = self.rel(scanner.scan(opts, prog))
        self.assertNotIn("web app/node_modules", found)  # removing it would take left-pad along
        self.assertTrue([n for n in prog.notes if "web app/node_modules" in n and "left-pad" in n], prog.notes)

    def test_skips_apply_when_the_root_is_reached_through_a_link(self) -> None:
        link = Path(self.tmp.name) / "link-to-fx"
        link.symlink_to(self.root)
        opts = scanner.Options(roots=[link], kinds=PROJECT_KINDS, skip=[guard.norm(self.root / "py")])
        found = [str(Path(i.path).relative_to(link)) for i in scanner.scan(opts)]
        self.assertFalse([p for p in found if p.startswith("py/")])
        self.assertIn("web app/node_modules", found)

    def test_skips_win_over_roots(self) -> None:
        web = self.root / "web app"
        for roots, skip in [([web], web), ([web / "node_modules"], web), ([self.root, web], web)]:
            prog = scanner.Progress()
            items = scanner.scan(scanner.Options(roots=roots, kinds=PROJECT_KINDS, skip=[skip]), prog)
            self.assertFalse([i.path for i in items if i.path.startswith(str(web))], (roots, skip))
        self.assertTrue([n for n in prog.notes if "Didn't scan" in n], prog.notes)

    def test_a_cache_inside_a_skipped_folder_is_left_out(self) -> None:
        cache = self.root / "cache-home" / ".bun" / "install" / "cache"
        cache.mkdir(parents=True)
        kind = kinds.Kind("bun", "cache", "bun", "", "", places=lambda: [cache])
        offered: list = []
        skips = scanner.Skips([guard.norm(self.root / "cache-home")])
        scanner._places(kind, scanner._Sizer(), scanner.Progress(), offered.append, skips, [self.root])
        self.assertEqual(offered, [])

    def link_folder(self, link: Path, target: Path) -> None:
        """A junction on Windows, which needs no rights there, and a symlink elsewhere."""
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
        else:
            link.symlink_to(target, target_is_directory=True)

    def offered_places(self, place: Path, children: bool, roots: list[Path]) -> tuple[list[scanner.Item], list[str]]:
        kind = kinds.Kind("test", "cache", "test", "", "", places=lambda: [place], children=children)
        offered: list[scanner.Item] = []
        prog = scanner.Progress()
        scanner._places(kind, scanner._Sizer(), prog, offered.append, scanner.Skips([]), roots)
        return offered, prog.notes

    def test_a_cache_that_leads_outside_is_left_out(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            top = guard.norm(d)
            root, outside = top / "root", top / "outside"
            root.mkdir()
            (outside / "cache" / "old").mkdir(parents=True)
            (outside / "cache" / "old" / "data").write_bytes(b"x" * 1_000_000)
            self.link_folder(root / "cache", outside / "cache")  # the cache itself is a link
            self.link_folder(root / "above", outside)  # a folder above it is
            for place in (root / "cache", root / "above" / "cache"):
                for children in (False, True):
                    with self.subTest(place=place.relative_to(root), children=children):
                        offered, notes = self.offered_places(place, children, [root])
                        self.assertEqual(offered, [])
                        self.assertEqual(len(notes), 1)
                        self.assertIn(str(outside / "cache"), notes[0])
            # Really inside a chosen folder: removal accepts it, so it is still offered.
            offered, notes = self.offered_places(root / "above" / "cache", False, [root, outside])
            self.assertEqual(([i.realpath for i in offered], notes), ([str(outside / "cache")], []))
            # An ordinary cache, outside the chosen folders as caches usually are.
            offered, notes = self.offered_places(outside / "cache", True, [root])
            self.assertEqual(([i.label for i in offered], notes), ([str(outside / "cache" / "old")], []))

    def test_a_cache_that_is_a_junction_is_left_out_wherever_it_leads(self) -> None:
        from unittest import mock

        cache = self.root / "a-cache"
        (cache / "old").mkdir(parents=True)
        self.assertEqual(len(self.offered_places(cache, False, [self.root])[0]), 1)
        with mock.patch.object(scanner, "is_junction", return_value=True):
            self.assertEqual(self.offered_places(cache, False, [self.root])[0], [])

    def test_skips_match_another_case_where_the_disk_ignores_case(self) -> None:
        web = self.root / "web app"
        other_case = self.root / "WEB APP"
        if not (other_case.exists() and os.path.samefile(web, other_case)):
            self.skipTest("this disk tells case apart")
        found = self.rel(self.scan(skip=[other_case]))
        self.assertFalse([p for p in found if p.startswith("web app/")])

    def test_scan_command_takes_skip(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = leftovers.main(["scan", "--root", str(self.root), "--skip", str(self.root / "py"), "--json"])
        self.assertEqual(code, 0)
        paths = [i["path"] for i in json.loads(out.getvalue())["items"]]
        self.assertFalse([p for p in paths if p.startswith(str(self.root / "py"))])
        self.assertTrue(paths)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            code = leftovers.main(["scan", "--root", str(self.root), "--skip", str(self.root / "nowhere")])
        self.assertEqual(code, 2)
        self.assertIn("no such folder to skip", err.getvalue())


class GuardTest(Fixture):
    def check(self, path: Path, **kw) -> str:
        args: dict[str, Any] = {
            "roots": [self.root],
            "allowed_places": [],
            "kind_id": "node_modules",
            "realpath": str(guard.norm(path)),
            "is_dir": True,
            "ident": guard.identity(os.lstat(path)) if os.path.lexists(path) else [],
        }
        args.update(kw)
        return guard.check_path(path, **args)

    def test_allows_a_leftover_inside_the_root(self) -> None:
        self.assertEqual(self.check(self.root / "web app" / "node_modules"), "")

    def test_refuses_home_system_root_and_outside(self) -> None:
        self.assertIn("home folder", self.check(Path.home(), realpath=str(guard.norm(Path.home()))))
        self.assertTrue(self.check(Path("/usr"), realpath="/usr"))
        self.assertIn("folder you chose", self.check(self.root))
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        self.assertIn("outside", self.check(outside))
        self.assertTrue(self.check(self.root / "project" / ".git"))

    def test_refuses_a_folder_swapped_for_a_link(self) -> None:
        target = self.root / "paper" / ".pdf-reader"
        real = str(guard.norm(target))
        remove.permanent(target)
        target.symlink_to(Path.home())
        self.assertIn("symbolic link", self.check(target, realpath=real))

    def test_refuses_when_a_folder_above_became_a_link(self) -> None:
        folder = self.root / "web app" / "node_modules"
        real = str(guard.norm(folder))
        moved = self.root / "moved"
        (self.root / "web app").rename(moved)
        (self.root / "web app").symlink_to(moved)
        self.assertIn("real location", self.check(folder, realpath=real))

    def test_refuses_a_folder_replaced_by_another_folder(self) -> None:
        items = {Path(i.path).parent.name: i for i in self.scan() if i.kind == "node_modules"}
        item = items["web app"]
        opts = scanner.Options(roots=[self.root], kinds=PROJECT_KINDS)
        folder = Path(item.path)
        folder.rename(folder.parent / "node_modules.old")
        (folder / "new-work").mkdir(parents=True)  # a different, real folder at the same path
        self.assertIn("isn't the one the scan found", remove.recheck(item, opts, []))
        for mode in ("trash", "permanent"):
            status, _ = remove.remove(item, mode, opts, [])
            self.assertEqual(status, "refused")
        self.assertTrue((folder / "new-work").is_dir())

    def test_hints_for_what_isnt_a_folder_to_scan(self) -> None:
        self.assertIn("kind of leftover", guard.folder_hint("./node_modules"))
        self.assertIn("tick “node_modules”", guard.folder_hint("~/web/node_modules/"))
        self.assertIn("relative path", guard.folder_hint("projects"))
        self.assertEqual(guard.folder_hint(str(self.root)), "")
        self.assertEqual(guard.folder_hint("~/Desktop/github"), "")
        session = server.Session()
        _, errors = session.parse({"where": "folders", "folders": "./node_modules", "kinds": ["node_modules"]})
        self.assertIn("kind of leftover", errors["folders"])

    def test_roots(self) -> None:
        self.assertEqual(guard.check_root(str(self.root))[0], self.root)
        self.assertIsNone(guard.check_root("/")[0])
        self.assertIsNone(guard.check_root(str(self.root / "nope"))[0])
        self.assertEqual(guard.check_root("~")[0], guard.norm(Path.home()))
        self.assertIsNone(guard.check_root(str(Path.home().parent))[0])

    def test_recheck_refuses_a_skipped_folder_moved_inside(self) -> None:
        kept = self.root / "py" / "kept"
        kept.mkdir()
        opts = scanner.Options(roots=[self.root], kinds=PROJECT_KINDS, skip=[kept])
        item = next(i for i in scanner.scan(opts) if i.path.endswith("web app/node_modules"))
        self.assertEqual(remove.recheck(item, opts, []), "")
        kept.rename(self.root / "web app" / "node_modules" / "left-pad" / "kept")  # after the scan
        self.assertIn("a folder you chose to skip", remove.recheck(item, opts, []))
        for mode in ("trash", "permanent"):
            self.assertEqual(remove.remove(item, mode, opts, [])[0], "refused")
        self.assertTrue((self.root / "web app" / "node_modules" / "left-pad" / "kept").is_dir())

    def test_recheck_refuses_when_it_cant_look_inside(self) -> None:
        from unittest import mock

        kept = self.root / "py" / "kept"
        kept.mkdir()
        opts = scanner.Options(roots=[self.root], kinds=PROJECT_KINDS, skip=[kept])
        item = next(i for i in scanner.scan(opts) if i.path.endswith("web app/node_modules"))
        left_pad = self.root / "web app" / "node_modules" / "left-pad"
        kept.rename(left_pad / "kept")
        real = os.scandir

        def scandir(path):
            if os.path.samefile(path, left_pad):
                raise PermissionError(13, "Permission denied", str(path))
            return real(path)

        with mock.patch.object(scanner.os, "scandir", scandir):
            self.assertIn("couldn't look inside", remove.recheck(item, opts, []))
            for mode in ("trash", "permanent"):
                self.assertEqual(remove.remove(item, mode, opts, [])[0], "refused")
        self.assertTrue((left_pad / "kept").is_dir())

    def test_skip_folders_takes_folders_only(self) -> None:
        log = self.root / "keep.log"
        log.write_text("x")
        _, errors = server.Session().parse({"where": "folders", "folders": str(self.root), "skip": str(log)})
        self.assertIn("Not a folder", errors["skip"])
        with contextlib.redirect_stderr(io.StringIO()) as err:
            code = leftovers.main(["scan", "--root", str(self.root), "--skip", str(log)])
        self.assertEqual(code, 2)
        self.assertIn("not a folder", err.getvalue())

    def test_recheck_needs_the_marker(self) -> None:
        items = {Path(i.path).parent.name: i for i in self.scan() if i.kind == "rust-target"}
        item = items["rüst crate"]
        opts = scanner.Options(roots=[self.root], kinds=PROJECT_KINDS)
        self.assertEqual(remove.recheck(item, opts, []), "")
        (self.root / "rüst crate" / "Cargo.toml").unlink()
        self.assertIn("no longer looks like", remove.recheck(item, opts, []))


class RemoveTest(Fixture):
    def test_permanent_removes_read_only_files(self) -> None:
        folder = self.root / "ro"
        (folder / "sub").mkdir(parents=True)
        f = folder / "sub" / "f"
        f.write_text("x")
        os.chmod(f, stat.S_IRUSR)
        os.chmod(folder / "sub", stat.S_IRUSR | stat.S_IXUSR)
        self.assertEqual(remove.permanent(folder), "")
        self.assertFalse(folder.exists())

    def test_permanent_refuses_a_disk_mounted_inside(self) -> None:
        from unittest import mock

        folder = self.root / "node_modules"
        (folder / "mnt" / "data").mkdir(parents=True)
        (folder / "mnt" / "data" / "keep").write_text("x")
        mount = str(folder / "mnt")
        real_lstat = os.lstat

        def lstat(path, *args, **kwargs):  # the folder "mnt" looks like another disk
            st = real_lstat(path, *args, **kwargs)
            if os.fspath(path) == mount:
                return os.stat_result((*st[:2], st.st_dev + 1, *st[3:]))
            return st

        with mock.patch.object(os, "lstat", lstat):
            self.assertEqual(scanner.other_disk_inside(str(folder)), mount)
            self.assertIn("another disk is mounted inside it", remove.permanent(folder))
        self.assertTrue((folder / "mnt" / "data" / "keep").exists())
        self.assertIsNone(scanner.other_disk_inside(str(folder)))

    def test_permanent_refuses_a_bind_mount_inside(self) -> None:
        from unittest import mock

        folder = self.root / "node_modules"
        (folder / "bound").mkdir(parents=True)
        point = os.path.join(os.path.realpath(folder), "bound")
        with mock.patch.object(scanner, "mount_points", lambda: ["/", point]):
            self.assertEqual(scanner.other_disk_inside(str(folder)), point)
            self.assertIn("another disk is mounted inside it", remove.permanent(folder))
        self.assertTrue(folder.exists())

    def test_permanent_refuses_a_bind_mount_at_the_folder_not_above(self) -> None:
        from unittest import mock

        folder = self.root / "node_modules"
        (folder / "x").mkdir(parents=True)
        real = os.path.realpath(folder)
        with mock.patch.object(scanner, "mount_points", lambda: ["/", real]):
            self.assertIn("it is a mount point", remove.permanent(folder))
        self.assertTrue((folder / "x").exists())
        with mock.patch.object(scanner, "mount_points", lambda: ["/", os.path.dirname(real)]):
            self.assertEqual(remove.permanent(folder), "")  # a mount above: just a folder on that disk
        self.assertFalse(folder.exists())

    def test_mount_table_unescapes_paths(self) -> None:
        table = self.root / "mountinfo"
        table.write_text(
            "22 1 8:1 / / rw - ext4 /dev/sda1 rw\n"
            "90 22 8:1 /data /home/me/my\\040work/node_modules/x rw - ext4 /dev/sda1 rw\n"
        )
        self.assertEqual(scanner.mount_points(str(table)), ["/", "/home/me/my work/node_modules/x"])

    @unittest.skipUnless(hasattr(os, "fwalk"), "no os.fwalk on Windows")
    def test_delete_leaves_a_disk_mounted_after_the_check(self) -> None:
        from unittest import mock

        folder = self.root / "node_modules"
        (folder / "mnt" / "data").mkdir(parents=True)
        (folder / "mnt" / "data" / "keep").write_text("x")
        (folder / "junk").write_text("x")
        mounted = {os.lstat(p).st_ino for p in [folder / "mnt", folder / "mnt" / "data"]}
        real_fstat = os.fstat

        def fstat(fd):  # "mnt" and all in it became another disk after permanent() checked
            st = real_fstat(fd)
            if st.st_ino in mounted:
                return os.stat_result((*st[:2], st.st_dev + 1, *st[3:]))
            return st

        with mock.patch.object(os, "fstat", fstat):
            errors = remove._delete_tree(folder)
        self.assertTrue((folder / "mnt" / "data" / "keep").exists())
        self.assertFalse((folder / "junk").exists())
        self.assertTrue(any("another disk is mounted there" in e for e in errors), errors)

    def test_permanent_when_another_item_has_the_same_hard_links(self) -> None:
        # The second one's size leaves out the shared file; that must not look like growth.
        for name in ("one", "two"):
            (self.root / name / "node_modules").mkdir(parents=True)
            (self.root / name / "package.json").write_text("{}", encoding="utf-8")
        shared = self.root / "one" / "node_modules" / "shared"
        shared.write_bytes(b"x" * 5_000_000)
        os.link(shared, self.root / "two" / "node_modules" / "shared")
        opts = scanner.Options(roots=[self.root], kinds={"node_modules"})
        items = [i for i in scanner.scan(opts) if Path(i.path).parent.name in ("one", "two")]
        first, second = sorted(items, key=lambda i: i.size or 0)
        self.assertEqual(remove.remove(first, "permanent", opts, [])[0], "done")
        (Path(second.path) / "new").write_bytes(b"x" * 3_000_000)
        self.assertEqual(remove.remove(second, "permanent", opts, [])[0], "changed")  # real growth still stops it

    def test_remove_through_the_session(self) -> None:
        session = server.Session()
        opts, errors = session.parse({"where": "folders", "folders": str(self.root), "kinds": ["venv"]})
        self.assertEqual(errors, {})
        assert opts is not None
        session.start(opts)
        assert session.thread is not None
        session.thread.join()
        [item] = [i for i in session.items.values() if i.path.endswith(".venv")]
        result = session.delete(item.id, "permanent")
        self.assertEqual(result["status"], "done", result)
        self.assertFalse(Path(item.path).exists())
        self.assertEqual(session.delete(item.id, "permanent")["status"], "refused")
        self.assertEqual(session.delete("not-an-id", "trash")["status"], "refused")
        log = Path(os.environ["LEFTOVER_CLEANER_STATE"]) / "log.jsonl"
        self.assertIn(item.path.replace("\\", "\\\\"), log.read_text(encoding="utf-8"))

    def session_with(self, item: scanner.Item) -> server.Session:
        session = server.Session()
        session.opts = scanner.Options(roots=[self.root], kinds=set())
        session.items = {item.id: item}
        return session

    def test_prune_runs_only_with_its_own_confirmation(self) -> None:
        marker = Path(self.tmp.name) / "ran"
        item = scanner.Item(
            id="p",
            kind="prune",
            label="engine system prune",
            size=0,
            how="tool",
            command=[sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"],
            alone=True,
        )
        session = self.session_with(item)
        self.assertEqual(session.delete("p", "trash")["status"], "refused")
        self.assertFalse(marker.exists())
        self.assertEqual(session.delete("p", "trash", scope_confirmed=True)["status"], "done")
        self.assertTrue(marker.exists())

    def test_two_requests_run_prune_once(self) -> None:
        runs = Path(self.tmp.name) / "runs"
        script = f"import time; open({str(runs)!r}, 'a').write('run\\n'); time.sleep(1)"
        item = scanner.Item(
            id="p",
            kind="prune",
            label="engine system prune",
            size=0,
            how="tool",
            command=[sys.executable, "-c", script],
            alone=True,
        )
        session = self.session_with(item)
        start = threading.Barrier(2)
        results: list[str] = []

        def request() -> None:
            start.wait()
            results.append(session.delete("p", "trash", scope_confirmed=True)["status"])

        threads = [threading.Thread(target=request) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), ["done", "refused"])
        self.assertEqual(runs.read_text().splitlines(), ["run"])
        self.assertEqual(session.delete("p", "trash", scope_confirmed=True)["status"], "refused")

    def test_a_log_failure_keeps_the_removal_visible(self) -> None:
        items = {Path(i.path).parent.name: i for i in self.scan() if i.kind == "node_modules"}
        item = items["web app"]
        blocker = Path(self.tmp.name) / "not-a-folder"
        blocker.write_text("x")
        os.environ["LEFTOVER_CLEANER_STATE"] = str(blocker / "state")  # can't be made: a file is in the way
        try:
            result = self.session_with(item).delete(item.id, "permanent")
        finally:
            os.environ["LEFTOVER_CLEANER_STATE"] = _STATE.name
        self.assertEqual(result["status"], "done", result)
        self.assertIn("log", result.get("log_error", ""))
        self.assertFalse(Path(item.path).exists())

    @unittest.skipUnless(
        sys.platform.startswith("linux") or os.environ.get("LEFTOVER_TEST_TRASH") == "1",
        "moves a test folder to your real Trash: set LEFTOVER_TEST_TRASH=1",
    )
    def test_trash(self) -> None:
        folder = self.root / "web app" / "node_modules"
        if sys.platform.startswith("linux"):
            os.environ["XDG_DATA_HOME"] = str(Path(self.tmp.name) / "data")
            os.environ["PATH"] = ""  # no gio: use the freedesktop Trash written in Python
        self.assertEqual(remove.trash(folder), "")
        self.assertFalse(folder.exists())
        if sys.platform.startswith("linux"):
            trash = Path(self.tmp.name) / "data" / "Trash"
            self.assertTrue((trash / "files" / "node_modules" / "left-pad").is_dir())
            self.assertIn("Path=", (trash / "info" / "node_modules.trashinfo").read_text())

    def test_parse_size(self) -> None:
        self.assertEqual(scanner.parse_size("1.5GB"), 1_500_000_000)
        self.assertEqual(scanner.parse_size("639 MB"), 639_000_000)
        self.assertEqual(scanner.parse_size("0B (virtual 7.8MB)"), 0)
        self.assertEqual(scanner.parse_size(125546420), 125546420)
        self.assertIsNone(scanner.parse_size("N/A"))


class ServerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.app = server.App(0)
        self.thread = threading.Thread(target=self.app.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.app.shutdown()
        self.app.server_close()

    def request(self, method: str, path: str, headers: dict | None = None, body: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.app.port, timeout=5)
        data = json.dumps(body).encode() if body is not None else None
        conn.request(method, path, body=data, headers=headers or {})
        r = conn.getresponse()
        try:
            return r.status, r.read()
        finally:
            conn.close()

    def page_headers(self) -> dict:
        host = f"127.0.0.1:{self.app.port}"
        return {"Origin": f"http://{host}", "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}

    def test_needs_the_token(self) -> None:
        self.assertEqual(self.request("GET", "/")[0], 404)
        self.assertEqual(self.request("GET", "/wrong/api/config")[0], 404)
        self.assertEqual(self.request("GET", f"/{self.app.token}/api/config")[0], 200)

    def test_refuses_other_hosts_and_origins(self) -> None:
        path = f"/{self.app.token}/api/delete"
        self.assertEqual(self.request("GET", f"/{self.app.token}/", {"Host": "evil.example"})[0], 403)
        self.assertEqual(self.request("POST", path, {"Content-Type": "application/json"}, {})[0], 403)
        bad = dict(self.page_headers(), Origin="http://evil.example")
        self.assertEqual(self.request("POST", path, bad, {})[0], 403)
        cross = dict(self.page_headers(), **{"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(self.request("POST", path, cross, {})[0], 403)
        status, body = self.request("POST", path, self.page_headers(), {"id": "nope"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "refused")

    def test_validates_scan_choices(self) -> None:
        status, body = self.request(
            "POST",
            f"/{self.app.token}/api/scan",
            self.page_headers(),
            {"where": "folders", "folders": "/\n", "kinds": [], "patterns": "a/b"},
        )
        self.assertEqual(status, 400)
        self.assertEqual(set(json.loads(body)["errors"]), {"folders", "patterns"})


class KindsTest(unittest.TestCase):
    def test_every_kind_is_described(self) -> None:
        for k in kinds.KINDS:
            self.assertIn(k.group, kinds.GROUPS)
            self.assertTrue(k.label and k.hint and k.restore, k.id)
            self.assertTrue(k.names or k.places or k.source or k.id == "self-ignoring", k.id)


if __name__ == "__main__":
    unittest.main()

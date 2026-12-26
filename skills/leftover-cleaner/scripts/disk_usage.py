#!/usr/bin/env python3
"""Show what fills a disk or a folder.

  disk_usage.py [FOLDER]          browse it, biggest first, in ncdu or gdu (default: the current folder)
  disk_usage.py --list [FOLDER]   print the biggest files and folders directly in it, and stop
  disk_usage.py --deleted         print deleted files that a running program keeps open: they take space
                                  until it closes them, and no folder shows them (macOS and Linux)

Without ncdu or gdu, or when the output isn't a terminal, it prints the list. It stays on one disk. This script
removes nothing, but ncdu and gdu can: `d` in them deletes for good, not to the Trash.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import queue
import shutil
import stat
import subprocess
import sys
import threading
from pathlib import Path

MAC = sys.platform == "darwin"
WIN = os.name == "nt"
MAC_DATA = "/System/Volumes/Data"
THREADS = 8


def human(n: int) -> str:
    size = float(n)
    for unit in ("B", "kB", "MB", "GB"):
        if size < 1000:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1000
    return f"{size:.1f} TB"


def scan_target(folder: str) -> str:
    """The folder to scan. On macOS / shows every user file twice, as /Users and as
    /System/Volumes/Data/Users, with one disk number for both, so staying on one disk doesn't help.
    The Data volume holds each file once; all it leaves out is macOS itself."""
    path = os.path.realpath(folder)
    return MAC_DATA if MAC and path == "/" and os.path.isdir(MAC_DATA) else path


def browser() -> list[str] | None:
    """The command that browses a folder, or None when neither program is installed."""
    ncdu = shutil.which("ncdu")
    if ncdu:
        return [ncdu, "-x"]
    for name in ("gdu-go", "gdu"):  # Homebrew calls it gdu-go, because coreutils has a gdu too: GNU du
        exe = shutil.which(name)
        if not exe:
            continue
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, check=False).stdout
        if "coreutils" not in out:
            # On Windows gdu never enters another disk, and older versions fail on --no-cross.
            return [exe] if WIN else [exe, "--no-cross"]
    return None


def install_hint() -> str:
    if WIN:
        return "winget install dundee.gdu"
    if MAC:
        return "brew install ncdu"
    return "your package manager, such as `apt install ncdu` or `dnf install ncdu`"


def is_folder(st: os.stat_result) -> bool:
    """A folder to go into: not a link, nor a Windows junction, which leads elsewhere."""
    junction = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", -1)
    return stat.S_ISDIR(st.st_mode) and getattr(st, "st_reparse_tag", 0) != junction


def entry_stat(e: os.DirEntry[str]) -> os.stat_result:
    """An entry's own stat, not following links. A Windows listing leaves a file's link count and identity
    at 0, so there the file itself is asked; if it can't be, the listing's size still counts."""
    st = e.stat(follow_symlinks=False)
    if WIN and not stat.S_ISDIR(st.st_mode):
        with contextlib.suppress(OSError):
            return os.lstat(e.path)
    return st


def measure(top: str) -> tuple[list[tuple[int, str, bool]], int]:
    """(size on disk, name, is a folder) of each entry directly in `top`, biggest first, and how many
    folders couldn't be read. A file with several hard links counts once."""
    top_dev = os.lstat(top).st_dev
    sizes: dict[str, int] = {}
    folders: set[str] = set()
    seen: set[tuple[int, int]] = set()
    unread = 0
    lock = threading.Lock()
    todo: queue.Queue[tuple[str, str]] = queue.Queue()  # a folder, and the entry of `top` it counts for

    def visit(folder: str, owner: str) -> None:
        nonlocal unread
        found: dict[str, int] = {}
        linked: list[tuple[str, tuple[int, int], int]] = []
        try:
            with os.scandir(folder) as entries:
                for e in entries:
                    name = owner or e.name
                    try:
                        st = entry_stat(e)
                    except OSError:
                        continue
                    if is_folder(st):
                        if not WIN and st.st_dev != top_dev:  # Windows listings have no disk numbers
                            continue
                        if not owner:
                            folders.add(name)
                        todo.put((e.path, name))
                    blocks = getattr(st, "st_blocks", None)
                    size = st.st_size if blocks is None else blocks * 512
                    if st.st_nlink > 1 and not stat.S_ISDIR(st.st_mode):
                        linked.append((name, (st.st_dev, st.st_ino), size))
                    else:
                        found[name] = found.get(name, 0) + size
        except OSError:
            with lock:
                unread += 1
        with lock:
            for name, key, size in linked:
                if key not in seen:
                    seen.add(key)
                    found[name] = found.get(name, 0) + size
            for name, size in found.items():
                sizes[name] = sizes.get(name, 0) + size

    def work() -> None:
        while True:
            folder, owner = todo.get()
            try:
                visit(folder, owner)
            finally:
                todo.task_done()

    todo.put((top, ""))
    for _ in range(THREADS):
        threading.Thread(target=work, daemon=True).start()
    todo.join()
    rows = [(size, name, name in folders) for name, size in sizes.items()]
    return sorted(rows, key=lambda r: (-r[0], r[1])), unread


def print_list(top: str, count: int) -> int:
    try:
        os.scandir(top).close()
    except OSError as e:
        print(f"error: can't read {top}: {e.strerror}", file=sys.stderr)
        return 1
    rows, unread = measure(top)
    total = sum(r[0] for r in rows)
    print(f"{human(total):>9}  {top}")
    for size, name, folder in rows[:count]:
        print(f"{human(size):>9}  {name}{os.sep if folder else ''}")
    if len(rows) > count:
        print(f"{human(sum(r[0] for r in rows[count:])):>9}  in {len(rows) - count} more (--top N shows more)")
    if unread:
        print(f"note: couldn't read {unread} folder(s), so their contents aren't counted.")
    disk = shutil.disk_usage(top)
    if total > disk.used:
        print(
            f"note: that is more than the {human(disk.used)} in use on the disk. Copies that share their data (APFS or "
            "Btrfs clones, such as Chrome's code_sign_clone folders) each count in full, so removing one frees less."
        )
    print(f"Disk: {human(disk.free)} free of {human(disk.total)}.")
    return 0


def parse_lsof(text: str) -> list[tuple[int, str, str, str]]:
    """(size, program, process id, path) of each deleted file in `lsof -F pcDisn` output, biggest first.
    A file that several programs or descriptors hold is listed once."""
    files: dict[tuple[str, str], tuple[int, str, str, str]] = {}
    pid = program = ""
    row: dict[str, str] = {}

    def keep() -> None:
        if row.get("s", "").isdigit():
            key = (row.get("D", ""), row.get("i", row.get("n", "")))
            files.setdefault(key, (int(row["s"]), program, pid, row.get("n", "?")))
        row.clear()

    for line in text.splitlines():
        tag, value = line[:1], line[1:]
        if tag in ("p", "f"):
            keep()
        if tag == "p":
            pid = value
        elif tag == "c":
            program = value
        else:
            row[tag] = value
    keep()
    return sorted(files.values(), key=lambda f: -f[0])


def lsof_problems(code: int, stderr: str) -> tuple[list[str], bool]:
    """What went wrong in an lsof run, and whether it failed rather than only warned. Exit status 1 with
    nothing on stderr is how some versions say that no file matched."""
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    if code not in (0, 1):
        how = f"was stopped by signal {-code}" if code < 0 else f"exited with status {code}"
        return [*lines, f"lsof {how}"], True
    # A warning (a file system it couldn't look at, on Linux) is two lines; the second has no "WARNING".
    warnings = [line for line in lines if "WARNING" in line or line.startswith("Output information may be incomplete")]
    return lines, len(warnings) < len(lines)


def print_deleted(count: int) -> int:
    if WIN:
        print("--deleted is for macOS and Linux: Windows doesn't normally delete a file that is still open.")
        return 0
    lsof = shutil.which("lsof") or shutil.which("lsof", path="/usr/sbin:/usr/bin:/sbin")
    if not lsof:
        print("error: --deleted needs lsof; install it with your package manager", file=sys.stderr)
        return 1
    # +L1: files with fewer than one link.
    run = subprocess.run(
        [lsof, "-nP", "+L1", "-F", "pcDisn"], capture_output=True, text=True, errors="replace", check=False
    )
    files = parse_lsof(run.stdout)
    problems, failed = lsof_problems(run.returncode, run.stderr)
    for line in problems[:5]:
        print(line, file=sys.stderr)
    if len(problems) > 5:
        print(f"and {len(problems) - 5} more lines from lsof", file=sys.stderr)
    if failed and not files:
        print("error: lsof failed, so there may be deleted files that are still open", file=sys.stderr)
        return 1
    for size, program, pid, path in files[:count]:
        print(f"{human(size):>9}  {program} (process {pid})  {path}")
    total = human(sum(f[0] for f in files))
    print(f"{len(files)} deleted but still open, {total}. Quit the program to free the space.")
    if problems:
        print("note: this may be incomplete: lsof reported problems.")
    if os.geteuid() != 0:
        print("note: only your own programs were checked. For all of them: sudo lsof -nP +L1")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="disk-usage", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("folder", nargs="?", default=".", help="default: the current folder")
    how = p.add_mutually_exclusive_group()
    how.add_argument("--list", action="store_true", help="print the biggest entries instead of browsing")
    how.add_argument("--deleted", action="store_true", help="print deleted files that are still open")
    p.add_argument("--top", type=int, default=20, metavar="N", help="how many lines to print (default: 20)")
    args = p.parse_args(argv)
    if args.top < 1:
        p.error("--top must be at least 1")
    if args.deleted:
        return print_deleted(args.top)
    folder = Path(args.folder).expanduser()
    if not folder.is_dir():
        print(f"error: no such folder: {args.folder}", file=sys.stderr)
        return 2
    top = scan_target(str(folder))
    if not args.list and sys.stdin.isatty() and sys.stdout.isatty():
        command = browser()
        if command:
            return subprocess.call([*command, top])
        print(f"To browse instead of this list, install ncdu or gdu: {install_hint()}\n", file=sys.stderr)
    return print_list(top, args.top)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):  # a file name the terminal's encoding can't show must not stop the list
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)

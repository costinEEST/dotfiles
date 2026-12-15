"""Remove one item: to the Trash or Recycle Bin, permanently, or with the tool's own command."""

from __future__ import annotations

import datetime as dt
import fnmatch
import os
import shutil
import stat
import subprocess
import sys
import urllib.parse
from pathlib import Path

import guard
from kinds import BY_ID, MAC, WIN, match, self_ignoring
from scanner import Item, Options, _Sizer, other_disk_inside, skipped_inside


def recheck(item: Item, opts: Options, allowed_places: list[Path]) -> str:
    """Why this item must not be deleted now, or "" when it may be."""
    if item.how == "tool":
        return "" if item.command else "no command to remove it"
    path = Path(item.path)
    why = guard.check_path(
        path,
        roots=opts.roots,
        allowed_places=allowed_places,
        kind_id=item.kind,
        realpath=item.realpath,
        is_dir=item.is_dir,
        ident=item.ident,
    )
    if why:
        return why
    kind = BY_ID.get(item.kind)
    if item.kind == "pattern":
        if not any(fnmatch.fnmatchcase(path.name, p) for p in opts.patterns):
            return "its name no longer matches your patterns"
    elif item.kind == "self-ignoring":
        if not self_ignoring(path):
            return "its .gitignore changed: it no longer ignores itself"
    elif kind and kind.names and match(path, {kind.id}) is None:
        return f"it no longer looks like {kind.label} (a file that marks it is gone)"
    if item.is_dir:
        why = skipped_inside(str(path), opts.skip_ids)
        if why:
            return why
    return ""


def _trash_mac(path: Path) -> str:
    if Path("/usr/bin/trash").exists():
        r = subprocess.run(["/usr/bin/trash", str(path)], capture_output=True, text=True, timeout=600, check=False)
        if r.returncode == 0 and not os.path.lexists(path):
            return ""
    script = 'on run argv\ntell application "Finder" to delete (POSIX file (item 1 of argv) as alias)\nend run'
    r = subprocess.run(["osascript", "-e", script, str(path)], capture_output=True, text=True, timeout=600, check=False)
    if r.returncode == 0 and not os.path.lexists(path):
        return ""
    return (r.stderr or r.stdout).strip() or "the Trash refused it"


def _trash_linux(path: Path) -> str:
    gio = shutil.which("gio")
    if gio:
        r = subprocess.run([gio, "trash", str(path)], capture_output=True, text=True, timeout=600, check=False)
        if r.returncode == 0:
            return ""
    # The freedesktop.org Trash in the home folder, when the item is on the same disk.
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    trash = data / "Trash"
    (trash / "files").mkdir(parents=True, exist_ok=True)
    (trash / "info").mkdir(parents=True, exist_ok=True)
    if os.lstat(path).st_dev != os.stat(trash / "files").st_dev:
        return "it is on another disk, which has no Trash here: choose Delete permanently instead"
    name, n = path.name, 1
    while (trash / "files" / name).exists() or (trash / "info" / f"{name}.trashinfo").exists():
        n += 1
        name = f"{path.name}.{n}"
    info = trash / "info" / f"{name}.trashinfo"
    stamp = dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    info.write_text(f"[Trash Info]\nPath={urllib.parse.quote(str(path))}\nDeletionDate={stamp}\n", encoding="utf-8")
    try:
        os.rename(path, trash / "files" / name)
    except OSError as e:
        info.unlink(missing_ok=True)
        return f"couldn't move it to the Trash: {e.strerror}"
    return ""


def _trash_windows(path: Path) -> str:
    method = "DeleteDirectory" if path.is_dir() else "DeleteFile"
    ps = (
        "Add-Type -AssemblyName Microsoft.VisualBasic; "
        f"[Microsoft.VisualBasic.FileIO.FileSystem]::{method}($env:LEFTOVER_PATH, 'OnlyErrorDialogs', 'SendToRecycleBin')"
    )
    env = dict(os.environ, LEFTOVER_PATH=str(path))  # passed in the environment, never inside the command text
    r = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
        env=env,
    )
    if r.returncode == 0 and not os.path.lexists(path):
        return ""
    return (r.stderr or r.stdout).strip() or "the Recycle Bin refused it"


def trash(path: Path) -> str:
    if MAC:
        return _trash_mac(path)
    if WIN:
        return _trash_windows(path)
    return _trash_linux(path)


def permanent(path: Path) -> str:
    """Delete for good, without following links or crossing into another disk.
    Read-only files are made writable first."""
    if not os.path.isdir(path) or os.path.islink(path):
        os.unlink(path)
        return ""
    mount = other_disk_inside(str(path))
    if mount == os.path.realpath(path):
        return "it is a mount point (another disk, or a bind mount); nothing was deleted. Unmount it first"
    if mount:
        return f"another disk is mounted inside it at {mount}; nothing was deleted. Unmount it first"
    errors = _delete_tree(path) if hasattr(os, "fwalk") else _delete_tree_windows(path)
    if errors:
        more = f" and {len(errors) - 3} more" if len(errors) > 3 else ""
        return "some files couldn't be deleted: " + "; ".join(errors[:3]) + more
    return ""


def _delete_tree(top: Path) -> list[str]:
    """Bottom-up, through open folder handles. Each folder's disk is checked on its handle just
    before its contents go, so a disk mounted after the check above is left alone too."""
    errors: list[str] = []
    dev = os.lstat(top).st_dev

    def remove_entry(name: str, fd: int) -> None:
        st = os.stat(name, dir_fd=fd, follow_symlinks=False)
        remove = os.rmdir if stat.S_ISDIR(st.st_mode) else os.unlink
        try:
            remove(name, dir_fd=fd)
        except PermissionError:
            os.chmod(fd, stat.S_IRWXU)  # a read-only folder: its entries can't go until it is writable
            remove(name, dir_fd=fd)

    def note(e: OSError) -> None:
        errors.append(f"{e.filename}: {e.strerror}")

    for folder, subfolders, files, fd in os.fwalk(top, topdown=False, follow_symlinks=False, onerror=note):
        if os.fstat(fd).st_dev != dev:
            errors.append(f"{folder}: another disk is mounted there, left alone")
            continue
        for name in [*files, *subfolders]:
            try:
                remove_entry(name, fd)
            except OSError as e:
                errors.append(f"{os.path.join(folder, name)}: {e.strerror}")
    if not errors:
        try:
            os.rmdir(top)
        except OSError as e:
            errors.append(f"{top}: {e.strerror}")
    return errors


def _delete_tree_windows(path: Path) -> list[str]:
    """Windows has no os.fwalk. shutil.rmtree doesn't enter junctions, the folders other volumes are mounted on."""
    errors: list[str] = []

    def retry(func, p, exc_info) -> None:
        try:
            os.chmod(os.path.dirname(p), stat.S_IRWXU)
            os.chmod(p, stat.S_IRWXU)
            func(p)
        except OSError as e:
            errors.append(f"{p}: {e.strerror}")

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=lambda f, p, e: retry(f, p, e))
    else:
        shutil.rmtree(path, onerror=retry)
    return errors


def run_command(cmd: list[str]) -> str:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, check=False)
    except (OSError, subprocess.SubprocessError) as e:
        return f"{Path(cmd[0]).name} failed: {e}"
    if r.returncode == 0:
        return ""
    msg = (r.stderr or r.stdout).strip().splitlines()
    return f"{Path(cmd[0]).name} said: " + (msg[-1] if msg else f"exit code {r.returncode}")


def remove(item: Item, mode: str, opts: Options, allowed_places: list[Path]) -> tuple[str, str]:
    """(status, message): status is done | refused | failed | changed."""
    why = recheck(item, opts, allowed_places)
    if why:
        return "refused", f"Not removed: {why}."
    if item.how in ("tool", "command"):
        err = run_command(item.command)
        return (
            ("failed", err)
            if err
            else ("done", "Removed with " + " ".join([Path(item.command[0]).name, *item.command[1:]]))
        )
    path = Path(item.path)
    if mode == "permanent":
        if item.is_dir and item.size is not None:
            now = _Sizer().measure(str(path), _never())[0]
            if now > item.size * 1.1 + 1_000_000:
                return "changed", f"It grew since the scan (now {now} bytes). Scan again before deleting it."
            why = recheck(item, opts, allowed_places)  # measuring took time: check again just before deleting
            if why:
                return "refused", f"Not removed: {why}."
        err = permanent(path)
        return ("failed", err) if err else ("done", "Deleted permanently")
    err = trash(path)
    return ("failed", err) if err else ("done", "Moved to the Trash" if not WIN else "Moved to the Recycle Bin")


def _never():
    import threading

    return threading.Event()

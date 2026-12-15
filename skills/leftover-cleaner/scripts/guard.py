"""What may be scanned and what may be deleted. Every delete passes `check_path` again, just before it happens."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from kinds import HOME, MAC, NAME_KINDS, WIN

# Folders a scan never goes into, and that are never deleted or used as a scan root.
SYSTEM = {
    Path("/"),
    Path("/System"),
    Path("/usr"),
    Path("/bin"),
    Path("/sbin"),
    Path("/etc"),
    Path("/var"),
    Path("/private"),
    Path("/Library"),
    Path("/Applications"),
    Path("/opt"),
    Path("/boot"),
    Path("/dev"),
    Path("/proc"),
    Path("/sys"),
    Path("/lib"),
    Path("/lib64"),
    Path("/root"),
    Path("/snap"),
    Path("/nix"),
    Path("/Users"),
    Path("/home"),
    Path("/Volumes"),
    Path("/mnt"),
    Path("/media"),
    Path("/cores"),
    Path("/tmp"),
}
if WIN:
    _drive = Path(os.environ.get("SYSTEMDRIVE", "C:") + "\\")
    SYSTEM |= {
        _drive,
        Path(os.environ.get("SYSTEMROOT", r"C:\Windows")),
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")),
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")),
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")),
        Path(os.environ.get("APPDATA", str(HOME / "AppData" / "Roaming"))),
        Path(os.environ.get("LOCALAPPDATA", str(HOME / "AppData" / "Local"))),
        HOME / "AppData",
        _drive / "Users",
    }

# Folders in the home folder that are never deleted as a whole.
HOME_KEEP = {
    "Desktop",
    "Documents",
    "Downloads",
    "Library",
    "Pictures",
    "Music",
    "Movies",
    "Videos",
    "Public",
    "Applications",
    "Dropbox",
    "OneDrive",
    "Google Drive",
    "iCloud Drive",
    "AppData",
    "go",
    "bin",
    "src",
    "Projects",
    "projects",
}

# Folders a scan of the home folder skips: installed tools and apps keep node_modules, venvs and builds of their own
# there (global npm packages in ~/.nvm, editor extensions in ~/.vscode, Go modules in ~/go/pkg/mod, uv tools...).
# The caches among them are offered as their own kinds instead.
HOME_SKIP = {"Library", "Applications", "AppData", "go", "Applications (Parallels)"}
# Folders skipped wherever they are.
SKIP_NAMES = {
    ".git",
    ".hg",
    ".svn",
    "site-packages",
    "dist-packages",
    ".Trash",
    ".Trashes",
    ".Spotlight-V100",
    ".fseventsd",
    ".DocumentRevisions-V100",
    "$RECYCLE.BIN",
    "System Volume Information",
}
# macOS packages (apps, libraries) look like folders: never look inside one.
PACKAGE_SUFFIXES = (
    ".app",
    ".framework",
    ".bundle",
    ".photoslibrary",
    ".musiclibrary",
    ".tvlibrary",
    ".xcarchive",
    ".plugin",
    ".kext",
    ".appex",
    ".xpc",
    ".pkg",
    ".imovielibrary",
    ".fcpbundle",
)


def norm(p: str | Path) -> Path:
    """Absolute path with ~ expanded and symlinks resolved."""
    return Path(os.path.realpath(os.path.expanduser(str(p))))


def is_under(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def same(a: Path, b: Path) -> bool:
    return os.path.normcase(str(a)) == os.path.normcase(str(b))


def is_system(path: Path) -> bool:
    return any(same(path, s) for s in SYSTEM) or (MAC and is_under(path, Path("/System")))


def folder_hint(text: str, example: str = "~/Desktop/github") -> str:
    """A sentence for a line typed where a folder to scan goes that is really something else, or "".

    The page has the same rules in page.js (folderHint), to say it as soon as the user leaves the box.
    """
    from kinds import GROUPS, NAME_KINDS  # here, not at the top: kinds imports nothing from guard

    raw = text.strip()
    name = re.split(r"[/\\]", raw.rstrip("/\\"))[-1]
    if name in NAME_KINDS:
        kind = NAME_KINDS[name][0]
        return (
            f"“{raw}” is a kind of leftover, not a folder to look in. To find every {name} folder, tick "
            f"“{kind.label}” under “{GROUPS[kind.group][0]}”, and type here the folder that holds your projects, "
            f"such as {example}, or choose My home folder."
        )
    if raw and not (raw.startswith(("~", "/", "\\")) or re.match(r"^[A-Za-z]:[/\\]", raw)):
        return (
            f"“{raw}” is a relative path, and the cleaner doesn't know which folder it starts from. "
            f"Start it with ~/ or /, such as {example}."
        )
    return ""


def check_root(text: str) -> tuple[Path | None, str]:
    """A folder the user asked to scan: (path, "") or (None, why not)."""
    raw = text.strip()
    if not raw:
        return None, "empty"
    p = norm(raw)
    if not p.exists():
        return None, f"{raw}: no such folder"
    if not p.is_dir():
        return None, f"{raw}: not a folder"
    if is_system(p) and not same(p, HOME):
        return None, f"{raw}: a system folder can't be scanned"
    if is_under(HOME, p) and not same(p, HOME):
        return None, f"{raw}: holds your home folder; choose the home folder or a folder inside it"
    return p, ""


def skip_dir(path: Path, name: str, home_scan: bool) -> bool:
    """A folder the scan doesn't go into."""
    if name in SKIP_NAMES or name.endswith(PACKAGE_SUFFIXES):
        return True
    if home_scan and same(path.parent, HOME) and (name in HOME_SKIP or name.startswith(".")):
        return True
    return is_system(path)


def identity(st: os.stat_result) -> list[int]:
    """What tells this file or folder apart from another one later put at the same path: disk, inode and, where the
    system records it, creation time (an inode number can be reused once the old one is gone)."""
    born = getattr(st, "st_birthtime_ns", None) or int(getattr(st, "st_birthtime", 0) * 1e9)
    return [st.st_dev, st.st_ino, born]


def check_path(
    path: Path,
    *,
    roots: list[Path],
    allowed_places: list[Path],
    kind_id: str,
    realpath: str,
    is_dir: bool,
    ident: list[int],
) -> str:
    """Why this path must not be deleted now, or "" when it may be. Checked just before each delete."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return "it's gone already"
    except OSError as e:
        return f"can't read it: {e.strerror}"
    if stat.S_ISLNK(st.st_mode):
        return "it is a symbolic link now"
    if is_dir != stat.S_ISDIR(st.st_mode):
        return "it changed from a folder to a file, or the other way round"
    if identity(st) != list(ident):
        return "it isn't the one the scan found: something else is at that path now"
    real = norm(path)
    if not same(real, Path(realpath)):
        return "its real location changed since the scan (a folder above it is a link now)"
    if is_system(real) or same(real, HOME) or is_under(HOME, real):
        return "it is a system folder or holds your home folder"
    if real.name in SKIP_NAMES or real.name.endswith(PACKAGE_SUFFIXES):
        return "it is a version-control folder, a system folder or an app"
    if same(real.parent, HOME) and real.name in HOME_KEEP:
        return "it is one of your home folder's own folders"
    if any(same(real, r) for r in roots):
        return "it is a folder you chose to scan, not something inside it"
    inside_root = any(is_under(real, r) for r in roots)
    in_place = any(same(real, p) or same(real.parent, p) for p in allowed_places)
    if not (inside_root or in_place):
        return "it is outside the folders you chose"
    if same(real.parent, HOME) and real.name not in NAME_KINDS and not in_place:
        return "a pattern can't remove a folder directly in your home folder"
    return ""

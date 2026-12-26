"""Find leftovers: a parallel os.scandir walk that stops at each match, then measures the matched folders.

Never follows symbolic links and stays on the disk each root is on. Sizes are allocated bytes (what deleting frees),
with hard-linked files counted once.
"""

from __future__ import annotations

import contextlib
import fnmatch
import json
import os
import queue
import re
import shutil
import stat
import subprocess
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

import guard
from kinds import BY_ID, KINDS, Kind, is_venv, match, self_ignoring

WORKERS = min(32, (os.cpu_count() or 4) + 4)


@dataclass
class Item:
    id: str
    kind: str
    label: str  # a path, or a tool's name for the thing
    size: int | None  # bytes; None when the tool doesn't say. A hard link counts in the first item that has it
    files: int = 0
    newest: float = 0.0  # newest change inside, seconds since 1970
    path: str = ""  # for files and folders
    realpath: str = ""
    is_dir: bool = True
    ident: list[int] = field(default_factory=list)  # guard.identity() at scan time
    root: str = ""
    how: str = "trash"  # trash | command | tool
    command: list[str] = field(default_factory=list)
    selectable: bool = True
    note: str = ""
    whole: int = 0  # bytes counting also the hard links that `size` leaves to another item
    alone: bool = False  # removed only on its own, with its own confirmation (system prune)


@dataclass
class Options:
    roots: list[Path]
    kinds: set[str]
    patterns: list[str] = field(default_factory=list)  # extra folder or file names, glob allowed
    skip: list[Path] = field(default_factory=list)
    min_size: int = 0
    min_age_days: int = 0
    # The skipped folders' identities, taken when the scan starts: a folder moved after that is
    # still known, so removal can refuse a leftover it was moved into.
    skip_ids: set[tuple[int, int]] = field(default_factory=set)


UNREAD_KEPT = 200


class Progress:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.folders = 0
        self.found = 0
        self.bytes = 0
        self.current = ""
        self.phase = "starting"
        self.notes: list[str] = []
        # Folders the walk couldn't list: what is in them wasn't looked at. The first few are kept by name.
        self.unread_count = 0
        self.unread: list[str] = []
        self.cancel = threading.Event()

    def couldnt_read(self, folder: str, why: str) -> None:
        with self.lock:
            self.unread_count += 1
            if len(self.unread) < UNREAD_KEPT:
                self.unread.append(f"{folder} ({why})")

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "folders": self.folders,
                "found": self.found,
                "bytes": self.bytes,
                "current": self.current,
                "phase": self.phase,
                "notes": list(self.notes),
                "unread_count": self.unread_count,
                "unread": list(self.unread),
            }


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


class _Sizer:
    """Allocated size of a folder, hard links counted once across the whole scan."""

    def __init__(self) -> None:
        self.seen: set[tuple[int, int]] = set()
        self.lock = threading.Lock()

    @staticmethod
    def _on_disk(st: os.stat_result) -> int:
        blocks = getattr(st, "st_blocks", None)
        return blocks * 512 if blocks is not None else st.st_size

    def file_bytes(self, st: os.stat_result) -> int:
        if st.st_nlink > 1:
            with self.lock:
                if _ident(st) in self.seen:
                    return 0
                self.seen.add(_ident(st))
        return self._on_disk(st)

    def measure(self, top: str, cancel: threading.Event) -> tuple[int, int, int, float]:
        """(bytes, bytes of the folder on its own, files, newest mtime), not following links or
        junctions, nor into another disk. The first leaves out hard links counted in an earlier folder."""
        total = whole = files = 0
        linked: set[tuple[int, int]] = set()  # in this folder
        newest = 0.0
        dev = None
        stack = [top]
        with contextlib.suppress(OSError):
            st = os.lstat(top)
            newest, dev = st.st_mtime, st.st_dev
        while stack and not cancel.is_set():
            d = stack.pop()
            try:
                with os.scandir(d) as it:
                    for e in it:
                        try:
                            st = e.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        if is_junction(st):
                            continue
                        newest = max(newest, st.st_mtime)
                        if stat.S_ISDIR(st.st_mode):
                            # Not a disk mounted inside it. Windows lists no disk numbers; a volume
                            # mounted in a folder is a junction there, skipped above.
                            if WIN or st.st_dev == dev:
                                stack.append(e.path)
                        else:
                            with contextlib.suppress(OSError):  # else the listing's size still counts
                                st = entry_stat(e)
                            files += 1
                            total += self.file_bytes(st)
                            if st.st_nlink > 1:
                                if _ident(st) in linked:
                                    continue
                                linked.add(_ident(st))
                            whole += self._on_disk(st)
            except OSError:
                continue
        return total, whole, files, newest


def mount_points(table: str = "/proc/self/mountinfo") -> list[str]:
    """Linux's mount table, bind mounts included: those keep the disk number, so only this shows them."""
    try:
        with open(table, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return []  # macOS and Windows: a mount is always another disk number
    # The fifth field is the mount point, with space, tab, newline and backslash written as \ooo.
    unescape = re.compile(r"\\([0-7]{3})")
    return [
        unescape.sub(lambda m: chr(int(m.group(1), 8)), line.split(" ")[4]) for line in lines if line.count(" ") >= 4
    ]


def other_disk_inside(top: str) -> str | None:
    """The first place at or inside `top` where another disk, or a bind mount, is mounted, or None.
    A mount above it is fine: then `top` is just a folder on that disk."""
    real = os.path.realpath(top)
    for point in mount_points():
        if point == real or point.startswith(real.rstrip(os.sep) + os.sep):
            return point
    dev = os.lstat(top).st_dev
    for folder, subfolders, _files in os.walk(top, followlinks=False):
        for name in subfolders:
            path = os.path.join(folder, name)
            with contextlib.suppress(OSError):
                if os.lstat(path).st_dev != dev:
                    return path
    return None


WIN = os.name == "nt"


def entry_stat(e: os.DirEntry) -> os.stat_result:
    """A listing entry's own stat, not following links. On Windows the listing leaves st_dev, st_ino
    and st_nlink at 0 (as Python's documentation says), so the file itself is asked."""
    return os.lstat(e.path) if WIN else e.stat(follow_symlinks=False)


def is_junction(st: os.stat_result) -> bool:
    """A Windows junction: a folder that leads to another place, also outside the scanned folder. Python
    calls it a folder, not a link. Other special folders, such as OneDrive's, are ordinary ones here."""
    return getattr(st, "st_reparse_tag", 0) == 0xA0000003  # stat.IO_REPARSE_TAG_MOUNT_POINT, Windows only


def _ident(st: os.stat_result) -> tuple[int, int]:
    return st.st_dev, st.st_ino


class Skips:
    """The folders to leave out, known by identity (disk and inode) rather than by name, so any
    spelling of one matches: another case on a disk that ignores case, a path through a link."""

    def __init__(self, folders) -> None:
        self.ids: dict[tuple[int, int], Path] = {}
        self.holders: dict[tuple[int, int], Path] = {}  # the folders above a skipped one
        for sk in folders:
            try:
                self.ids[_ident(os.stat(sk))] = Path(sk)
            except OSError:
                continue
            for parent in Path(sk).parents:
                with contextlib.suppress(OSError):
                    self.holders.setdefault(_ident(os.stat(parent)), Path(sk))

    def skipped(self, st: os.stat_result) -> bool:
        return _ident(st) in self.ids

    def held(self, st: os.stat_result) -> Path | None:
        """The skipped folder inside this one: removing this one would take it along."""
        return self.holders.get(_ident(st))

    def covering(self, path: str | Path) -> Path | None:
        """The skipped folder that `path` is, or is inside."""
        if not self.ids:
            return None
        p = Path(os.path.abspath(path))
        for folder in [p, *p.parents]:
            with contextlib.suppress(OSError):
                sk = self.ids.get(_ident(os.stat(folder)))
                if sk:
                    return sk
        return None


def skipped_inside(top: str, ids: set[tuple[int, int]]) -> str | None:
    """Why removing `top` could take a skipped folder (known by identity) along, or None.

    A folder it can't read might hold one, so that refuses too: removal would carry it along unseen.
    """
    if not ids:
        return None
    stack = [top]
    while stack:
        folder = stack.pop()
        try:
            dev = os.lstat(folder).st_dev
            with os.scandir(folder) as it:
                for e in it:
                    if not e.is_dir(follow_symlinks=False):
                        continue
                    # inode() needs no system call where the listing has it (not on Windows).
                    ident = _ident(entry_stat(e)) if WIN else (dev, e.inode())
                    if ident in ids:
                        return f"a folder you chose to skip is now inside it, at {e.path}"
                    stack.append(e.path)
        except OSError as e:
            return f"couldn't look inside {folder} ({e.strerror}) to make sure no folder you chose to skip is there"
    return None


def _keep(item: Item, opts: Options, now: float) -> bool:
    if item.size is not None and item.size < opts.min_size:
        return False
    return not (opts.min_age_days and item.newest and item.newest > now - opts.min_age_days * 86400)


def _walk(opts: Options, prog: Progress, sizer: _Sizer, add) -> None:
    """Walk the roots in parallel; each match is measured and passed to add()."""
    q: queue.Queue = queue.Queue()
    skips = Skips(guard.norm(sk) for sk in opts.skip)
    for root in opts.roots:
        kept = skips.covering(root)  # skips win: a root that is or is in a skipped folder isn't scanned
        if kept:
            with prog.lock:
                prog.notes.append(f"Didn't scan {root}: it is or is inside {kept}, a folder you chose to skip.")
            continue
        try:
            q.put((root, root, os.lstat(root).st_dev))
        except OSError as e:
            with prog.lock:
                prog.notes.append(f"Couldn't read {root}: {e.strerror}")
    home_scan = any(guard.same(r, guard.HOME) for r in opts.roots)
    self_ignore = "self-ignoring" in opts.kinds
    venv_on = "venv" in opts.kinds
    # Linux mount points below a root, as the walk spells them (a root may be reached through a
    # link). A bind mount keeps the disk number, so the st_dev check below can't see it.
    mounts: set[str] = set()
    table = mount_points()
    for root in opts.roots:
        real = os.path.realpath(root).rstrip(os.sep)
        mounts |= {str(root).rstrip(os.sep) + m[len(real) :] for m in table if m.startswith(real + os.sep)}

    def found(path: Path, root: Path, kind_id: str, is_dir: bool) -> None:
        st = os.lstat(path)  # before measuring: the identity checked again before removal
        kept = skips.held(st) if is_dir else None
        if kept:
            with prog.lock:
                prog.notes.append(f"Left out {path}: it holds {kept}, a folder you chose to skip.")
            return
        if is_dir:
            size, whole, files, newest = sizer.measure(str(path), prog.cancel)
        else:
            size, whole, files, newest = sizer.file_bytes(st), 0, 1, st.st_mtime
        add(
            Item(
                id=_new_id(),
                kind=kind_id,
                label=str(path),
                size=size,
                whole=whole,
                files=files,
                newest=newest,
                path=str(path),
                realpath=str(guard.norm(path)),
                is_dir=is_dir,
                ident=guard.identity(st),
                root=str(root),
            )
        )

    def visit(folder: Path, root: Path, dev: int) -> None:
        with prog.lock:
            prog.folders += 1
            prog.current = str(folder)
        try:
            entries = list(os.scandir(folder))
        except OSError as e:
            prog.couldnt_read(str(folder), e.strerror or type(e).__name__)
            return
        has_ignore = any(e.name == ".gitignore" for e in entries)
        if self_ignore and has_ignore and not guard.same(folder, root) and self_ignoring(folder):
            found(folder, root, "self-ignoring", True)
            return
        # A virtual environment under any name: known by what it holds, seen in this listing.
        if (
            venv_on
            and not guard.same(folder, root)
            and any(e.name == "pyvenv.cfg" and e.is_file(follow_symlinks=False) for e in entries)
            and is_venv(folder, {e.name for e in entries})
        ):
            found(folder, root, "venv", True)
            return
        for e in entries:
            if prog.cancel.is_set():
                return
            try:
                if WIN and is_junction(e.stat(follow_symlinks=False)):
                    continue  # leads elsewhere: neither a leftover nor a place to look
                is_dir = e.is_dir(follow_symlinks=False)
                if not is_dir and not opts.patterns:
                    continue
                path = Path(e.path)
                skipped = is_dir and guard.skip_dir(path, e.name, home_scan)
                if skipped and e.name in guard.SKIP_NAMES:
                    continue  # never .git and the like, not even by a pattern
                st = entry_stat(e) if is_dir else None
                if st and (st.st_dev != dev or e.path in mounts):
                    continue  # another disk mounted here: neither a leftover nor a place to look
                if st and skips.skipped(st):
                    continue  # a folder the user chose to skip: never a leftover, never entered
                if opts.patterns and not skipped and any(fnmatch.fnmatchcase(e.name, p) for p in opts.patterns):
                    if not e.is_symlink():
                        found(path, root, "pattern", is_dir)
                    continue
                if not is_dir:
                    continue
                kind = match(path, opts.kinds)
                if kind:
                    found(path, root, kind.id, True)
                    continue
                if skipped:
                    continue
                q.put((path, root, dev))
            except OSError:
                continue

    def worker() -> None:
        while True:
            job = q.get()
            try:
                if job is None:
                    return
                if not prog.cancel.is_set():
                    visit(*job)
            finally:
                q.task_done()

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(WORKERS)]
    for t in threads:
        t.start()
    q.join()
    for _ in threads:
        q.put(None)
    for t in threads:
        t.join()


def _leads_elsewhere(place: Path, roots: list[Path]) -> bool:
    """Whether a cache's fixed place is a link or junction, or is reached through one and is really outside
    the chosen folders. Removal refuses both, so they aren't measured or offered."""
    if place.is_symlink() or is_junction(os.lstat(place)):
        return True
    real = guard.norm(place)
    return not guard.same(real, place) and not any(guard.is_under(real, r) for r in roots)


def _places(kind: Kind, sizer: _Sizer, prog: Progress, add, skips: Skips, roots: list[Path]) -> None:
    assert kind.places is not None
    command = kind.command() if kind.command else None
    for place in kind.places():
        if _leads_elsewhere(place, roots):
            with prog.lock:
                prog.notes.append(
                    f"Left out {place}: a link leads from there to {guard.norm(place)}, so the cleaner can't remove it."
                )
            continue
        targets = (
            sorted(p for p in place.iterdir() if p.is_dir() and not p.is_symlink() and not is_junction(os.lstat(p)))
            if kind.children
            else [place]
        )
        for t in targets:
            if skips.covering(t):  # the cache is, or is inside, a skipped folder
                continue
            st = os.lstat(t)
            kept = skips.held(st)
            if kept:
                with prog.lock:
                    prog.notes.append(f"Left out {t}: it holds {kept}, a folder you chose to skip.")
                continue
            size, whole, files, newest = sizer.measure(str(t), prog.cancel)
            item = Item(
                id=_new_id(),
                kind=kind.id,
                label=str(t),
                size=size,
                whole=whole,
                files=files,
                newest=newest,
                path=str(t),
                realpath=str(guard.norm(t)),
                ident=guard.identity(st),
                root=str(place),
            )
            if command and not kind.children:
                item.how, item.command = "command", command
            add(item)


# --- Containers and models -------------------------------------------------------------------------------------

PRUNE_SCOPE = "Runs system prune, which removes whatever is unused at the moment it runs, not only what the scan saw: every stopped container (also one that stopped after the scan), unused networks, dangling images, build cache (Docker) and unused pods (Podman). Volumes, tagged images and running containers are kept."

_UNITS = {
    "B": 1,
    "KB": 1000,
    "MB": 1000**2,
    "GB": 1000**3,
    "TB": 1000**4,
    "KIB": 1024,
    "MIB": 1024**2,
    "GIB": 1024**3,
    "TIB": 1024**4,
}


def parse_size(text) -> int | None:
    """'1.2GB', '639 MB', '0B (virtual 7.8MB)' or a number of bytes."""
    if isinstance(text, (int, float)):
        return int(text)
    if not isinstance(text, str) or not text.strip():
        return None
    s = text.strip().split("(")[0].strip().upper().replace(" ", "")
    num = s.rstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    unit = s[len(num) :] or "B"
    try:
        return int(float(num) * _UNITS.get(unit, 1))
    except ValueError:
        return None


def _run_json(cmd: list[str]) -> list[dict]:
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=True).stdout.strip()
    if not out:
        return []
    if out.startswith("["):
        return json.loads(out)
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def _name(row: dict) -> str:
    for key in ("Names", "Name", "Repository"):
        v = row.get(key)
        if isinstance(v, list) and v:
            return ", ".join(v)
        if isinstance(v, str) and v and v != "<none>":
            if key == "Repository" and row.get("Tag") and row["Tag"] != "<none>":
                return f"{v}:{row['Tag']}"
            return v
    return "<none>"


def _containers(engine: str, kinds: set[str], prog: Progress, add) -> None:
    exe = shutil.which(engine)
    if not exe:
        return
    try:
        subprocess.run([exe, "info"], capture_output=True, timeout=20, check=True)
    except (subprocess.SubprocessError, OSError):
        start = "podman machine start" if engine == "podman" else f"start {engine.capitalize()}"
        with prog.lock:
            prog.notes.append(
                f"{engine.capitalize()} isn't running, so its images and containers weren't checked. "
                f"Start it ({start}), then scan again."
            )
        return
    try:
        if "images" in kinds:
            for row in _run_json([exe, "images", "--format", "json"]):
                image_id = row.get("Id") or row.get("ID")
                if not image_id:
                    continue
                used = row.get("Containers")
                in_use = isinstance(used, int) and used > 0
                add(
                    Item(
                        id=_new_id(),
                        kind="images",
                        label=f"{engine}: {_name(row)} ({str(image_id)[:12]})",
                        size=parse_size(row.get("Size")),
                        how="tool",
                        command=[exe, "image", "rm", str(image_id)],
                        selectable=not in_use,
                        note="used by a container" if in_use else "",
                    )
                )
        if "containers" in kinds:
            for row in _run_json([exe, "ps", "-a", "--format", "json"]):
                cid = row.get("Id") or row.get("ID")
                state = str(row.get("State", "")).lower()
                if not cid:
                    continue
                running = state in ("running", "paused", "restarting")
                add(
                    Item(
                        id=_new_id(),
                        kind="containers",
                        label=f"{engine}: {_name(row)} ({str(cid)[:12]}, {row.get('Image', '')})",
                        size=None,
                        how="tool",
                        command=[exe, "container", "rm", str(cid)],
                        selectable=not running,
                        note="running: stop it first" if running else "",
                    )
                )
        if "volumes" in kinds:
            unused = {
                r.get("Name") for r in _run_json([exe, "volume", "ls", "--filter", "dangling=true", "--format", "json"])
            }
            for row in _run_json([exe, "volume", "ls", "--format", "json"]):
                name = row.get("Name")
                if not name:
                    continue
                add(
                    Item(
                        id=_new_id(),
                        kind="volumes",
                        label=f"{engine}: volume {name}",
                        size=None,
                        how="tool",
                        command=[exe, "volume", "rm", name],
                        selectable=name in unused,
                        note="" if name in unused else "used by a container",
                    )
                )
        if "prune" in kinds:
            # system df's "reclaimable" counts every unused image, but prune without --all removes only dangling
            # ones: add up those instead. Build cache isn't counted, so this is a lower bound at scan time; what prune
            # removes is decided when it runs, which the page's own confirmation for it says.
            dangling = _run_json([exe, "images", "--filter", "dangling=true", "--format", "json"])
            reclaim = sum(parse_size(r.get("Size")) or 0 for r in dangling)
            add(
                Item(
                    id=_new_id(),
                    kind="prune",
                    label=f"{engine} system prune (keeps volumes and tagged images)",
                    size=reclaim,
                    how="tool",
                    command=[exe, "system", "prune", "--force"],
                    note=f"at scan time {len(dangling)} dangling images; what it removes is decided when it runs",
                    alone=True,
                )
            )
    except (subprocess.SubprocessError, OSError, json.JSONDecodeError, ValueError) as e:
        with prog.lock:
            prog.notes.append(f"Couldn't read {engine}'s list: {e}")


def _ollama(prog: Progress, add) -> None:
    exe = shutil.which("ollama")
    if not exe:
        return
    try:
        out = subprocess.run([exe, "list"], capture_output=True, text=True, timeout=20, check=True).stdout
    except (subprocess.SubprocessError, OSError):
        with prog.lock:
            prog.notes.append("Ollama isn't running, so its models weren't checked. Start Ollama, then scan again.")
        return
    rows = [line.split() for line in out.splitlines()[1:]]
    rows = [c for c in rows if len(c) >= 4]
    by_id: dict[str, list[str]] = {}
    for c in rows:
        by_id.setdefault(c[1], []).append(c[0])
    for c in rows:
        name, model_id = c[0], c[1]
        twins = [n for n in by_id[model_id] if n != name]
        note = f"same files as {', '.join(twins)}: frees space only when both are removed" if twins else ""
        add(
            Item(
                id=_new_id(),
                kind="ollama",
                label=f"ollama: {name}",
                size=parse_size(c[2] + c[3]),
                how="tool",
                command=[exe, "rm", name],
                note=note,
            )
        )


def scan(opts: Options, prog: Progress | None = None) -> list[Item]:
    """Everything the options ask for, largest first within each kind."""
    prog = prog or Progress()
    sizer = _Sizer()
    items: list[Item] = []
    now = time.time()
    opts.skip_ids = set(Skips(guard.norm(sk) for sk in opts.skip).ids)

    def add(item: Item) -> None:
        if not _keep(item, opts, now):
            return
        with prog.lock:
            items.append(item)
            prog.found += 1
            prog.bytes += item.size or 0

    tool_kinds = {k.id for k in KINDS if k.source == "containers"} & opts.kinds
    if tool_kinds or "ollama" in opts.kinds:
        prog.phase = "asking Docker, Podman and Ollama"
        for engine in ("docker", "podman", "nerdctl"):
            if tool_kinds and not prog.cancel.is_set():
                _containers(engine, tool_kinds, prog, add)
        if "ollama" in opts.kinds and not prog.cancel.is_set():
            _ollama(prog, add)
    prog.phase = "measuring caches"
    skips = Skips(guard.norm(sk) for sk in opts.skip)
    for kind in KINDS:
        if kind.places and kind.id in opts.kinds and not prog.cancel.is_set():
            _places(kind, sizer, prog, add, skips, opts.roots)
    if opts.roots:
        prog.phase = "looking in your folders"
        _walk(opts, prog, sizer, add)
    prog.phase = "cancelled" if prog.cancel.is_set() else "done"
    order = {k.id: i for i, k in enumerate(KINDS)}
    items.sort(key=lambda i: (order.get(i.kind, 99), -(i.size or 0), i.label))
    return items


def as_json(items: list[Item]) -> list[dict]:
    return [asdict(i) for i in items]


def kind_of(item: Item) -> Kind | None:
    return BY_ID.get(item.kind)

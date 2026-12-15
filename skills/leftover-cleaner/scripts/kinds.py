"""The kinds of leftovers: how each is recognised, where it lives and how it is removed.

Three ways to find one:
- by folder name under the folders the user chose (`names`), checked with `marker` when a name alone is not enough;
- in fixed places such as `~/.npm` (`places`), removed with the tool's own command when it has one (`command`);
- by asking a tool (`source`: Docker, Podman, nerdctl, Ollama), removed only with that tool's own command.
"""

from __future__ import annotations

import base64
import contextlib
import csv
import hashlib
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

HOME = Path.home()
MAC = sys.platform == "darwin"
WIN = os.name == "nt"


def _env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value) if value else default


LOCALAPPDATA = _env_path("LOCALAPPDATA", HOME / "AppData" / "Local")
XDG_CACHE = _env_path("XDG_CACHE_HOME", HOME / ".cache")
XDG_DATA = _env_path("XDG_DATA_HOME", HOME / ".local" / "share")


def has(*names: str) -> Callable[[Path], bool]:
    """Marker: one of these files is next to the matched folder (in its parent). A glob is allowed (*.csproj)."""

    def check(folder: Path) -> bool:
        for n in names:
            found = folder.parent.glob(n) if "*" in n else [folder.parent / n]
            if any(p.is_file() for p in found):
                return True
        return False

    return check


def inside(*names: str) -> Callable[[Path], bool]:
    """Marker: one of these files is inside the matched folder."""

    def check(folder: Path) -> bool:
        return any((folder / n).is_file() for n in names)

    return check


def _holds_state(folder: Path) -> bool:
    """A Terraform state file somewhere inside (state kept at a custom path), or a part that can't be read."""
    unreadable: list[OSError] = []
    for _top, _dirs, files in os.walk(folder, onerror=unreadable.append):
        if any(f.endswith((".tfstate", ".tfstate.backup")) for f in files):
            return True
    return bool(unreadable)


def both(*markers: Callable[[Path], bool]) -> Callable[[Path], bool]:
    return lambda folder: all(m(folder) for m in markers)


def holds_folder(*names: str) -> Callable[[Path], bool]:
    """Marker: one of these folders is inside the matched folder."""
    return lambda folder: any((folder / n).is_dir() for n in names)


# A virtual environment has the same few things whatever its name. Under another name than these, it
# is taken for one only when its name says so (.venv-dev, my-venv) and everything in it is the
# environment's own: a project made into a venv in place (python3 -m venv .) is never offered.
VENV_NAMES = (".venv", "venv", "env")
VENV_PARTS = {
    *("bin", "Scripts", "lib", "Lib", "lib64", "include", "Include", "share", "etc", "man"),
    *("pyvenv.cfg", ".gitignore", "CACHEDIR.TAG", ".lock", ".DS_Store"),
}
_VENV_SCRIPTS = re.compile(
    r"(activate(\.\w+)?|Activate\.ps1|activate_this\.py|deactivate\.bat|pydoc\.bat|pythonw?[0-9.]*(\.exe)?)",
)
_VENV_LIB = re.compile(r"(python[0-9.]+|site-packages|site)")


# A venv's Python, /path/bin/python3.13 or C:\path\Scripts\python.exe: the venv's folder is group 1.
_PYTHON_PATH = re.compile(
    rb"(/[^\0\n\"']*?|[A-Za-z]:\\[^\0\r\n\"]*?)[/\\](?:bin|Scripts)[/\\]pythonw?[0-9.]*(?:\.exe)?"
)


def _made_by_the_venv(script: Path, venv: Path) -> bool:
    """A program pip or uv put in the venv: a link, a known script, or one that runs this venv's Python."""
    if script.is_symlink() or _VENV_SCRIPTS.fullmatch(script.name):
        return True
    if not script.is_file():
        return False
    try:
        with open(script, "rb") as f:
            head = f.read(1 << 20 if script.suffix.lower() == ".exe" else 1024)
    except OSError:
        return False
    if script.suffix.lower() == ".exe":  # a Windows launcher holds the path among its bytes
        return any(_same_folder(m.group(1), venv) for m in _PYTHON_PATH.finditer(head))
    # Only the two forms pip and uv write, never a mention further down: a first line
    # #!/path/bin/python, or #!/bin/sh followed by '''exec' "/path/bin/python" "$0" "$@".
    lines = head.split(b"\n")
    exec_line = b"'''exec' \""
    if lines[0].startswith(b"#!/bin/sh") and len(lines) > 1 and lines[1].startswith(exec_line):
        command = lines[1][len(exec_line) :].split(b'"')[0]
    elif lines[0].startswith(b"#!"):
        command = lines[0][2:].strip()
    else:
        return False
    m = _PYTHON_PATH.fullmatch(command)
    return bool(m) and _same_folder(m.group(1), venv)


def _same_folder(path: bytes, venv: Path) -> bool:
    with contextlib.suppress(OSError):
        return os.path.samefile(path.decode("utf-8", "surrogateescape"), venv)  # any spelling of it
    return False


def _recorded(folder: Path) -> dict[str, tuple[str, str]] | None:
    """Every file the venv's packages installed, with its hash and size, as pip and uv list them in each
    package's RECORD. None when a RECORD can't be read: then nothing in the folder can be vouched for."""
    files: dict[str, tuple[str, str]] = {}
    for record in [
        *folder.glob("lib*/python*/site-packages/*.dist-info/RECORD"),
        *folder.glob("Lib/site-packages/*.dist-info/RECORD"),
    ]:
        site = record.parent.parent
        try:
            with open(record, encoding="utf-8", newline="") as f:
                for row in csv.reader(f):
                    if len(row) == 3:
                        files[os.path.normcase(os.path.realpath(site / row[0]))] = (row[1], row[2])
                    elif row:
                        return None
        except (OSError, UnicodeDecodeError, csv.Error):
            return None
    return files


def _as_installed(path: Path, recorded: dict[str, tuple[str, str]]) -> bool:
    """The file is one a package installed, unchanged: its size and sha256 match what RECORD lists."""
    if path.is_symlink():
        return False
    entry = recorded.get(os.path.normcase(os.path.realpath(path)))
    if not entry or not entry[0].startswith("sha256="):
        return False
    digest, size = entry
    try:
        # ASCII digits only: "²" is a digit to isdigit(), and int() refuses it.
        if not (size.isascii() and size.isdigit()) or path.stat().st_size != int(size):
            return False
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    except OSError:
        return False
    return base64.urlsafe_b64encode(h.digest()).rstrip(b"=").decode() == digest[len("sha256=") :]


def _only_the_venvs_own(folder: Path, names: set[str]) -> bool:
    if "venv" not in folder.name.lower() or not (names & {"bin", "Scripts"}) or not names <= VENV_PARTS:
        return False
    try:
        for part in ("lib", "Lib", "lib64", "include", "Include"):
            if part in names and not all(_VENV_LIB.fullmatch(n) for n in os.listdir(folder / part)):
                return False  # it holds something besides pythonX.Y/: a header or library of yours
        for scripts in ("bin", "Scripts"):
            if scripts in names and not all(_made_by_the_venv(e, folder) for e in (folder / scripts).iterdir()):
                return False
        # share/, etc/ and man/ hold whatever packages put there, so each file must be one a package
        # recorded installing, unchanged: a file of yours, or one you edited, means more than a venv.
        data = [part for part in ("share", "etc", "man") if part in names]
        if data:
            recorded = _recorded(folder)
            if recorded is None:
                return False
            for part in data:
                unreadable: list[OSError] = []
                for top, _dirs, files in os.walk(folder / part, onerror=unreadable.append):
                    if not all(_as_installed(Path(top) / f, recorded) for f in files):
                        return False
                if unreadable:
                    return False
    except OSError:
        return False
    return True


def is_venv(folder: Path, names: set[str] | None = None) -> bool:
    """`names`: what the folder holds, when the caller has listed it already."""
    if not (folder / "pyvenv.cfg").is_file() or (folder / "pyvenv.cfg").is_symlink():
        return False
    if folder.name in VENV_NAMES:
        return True
    if names is None:
        try:
            names = set(os.listdir(folder))
        except OSError:
            return False
    return _only_the_venvs_own(folder, names)


def self_ignoring(folder: Path) -> bool:
    """The folder's own .gitignore holds only `*`: tools that make a library or cache folder write that.

    Not a folder with pyvenv.cfg: venv writes that .gitignore too, also into a project made into a venv
    in place, so the venv check decides those.
    """
    if os.path.lexists(folder / "pyvenv.cfg"):
        return False
    try:
        text = (folder / ".gitignore").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    return lines == ["*"]


@dataclass(frozen=True)
class Kind:
    id: str
    group: str  # project | library | cache | tool
    label: str
    hint: str  # what it is
    restore: str  # how to get it back
    default: bool = True
    names: tuple[str, ...] = ()
    prefixes: tuple[str, ...] = ()  # names starting with one of these, checked like names
    marker: Callable[[Path], bool] | None = None
    places: Callable[[], list[Path]] | None = None  # fixed folders
    children: bool = False  # each child of a place is one item (one model, one project's build data)
    command: Callable[[], list[str] | None] | None = None  # the tool's own clean command, or None to use the Trash
    source: str = ""  # docker | podman | nerdctl | ollama
    warn: str = ""  # shown in the confirmation dialog
    extra: dict = field(default_factory=dict)


def _tool(name: str) -> str | None:
    return shutil.which(name)


def _ask(cmd: list[str]) -> str:
    """One line of output from a tool, or "" when it is missing or fails."""
    exe = _tool(cmd[0])
    if not exe:
        return ""
    try:
        out = subprocess.run([exe, *cmd[1:]], capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip().splitlines()[0] if out.returncode == 0 and out.stdout.strip() else ""


def _first(*paths: Path) -> list[Path]:
    return [p for p in paths if p.is_dir()][:1]


def _cmd(*argv: str) -> Callable[[], list[str] | None]:
    def make() -> list[str] | None:
        exe = _tool(argv[0])
        return [exe, *argv[1:]] if exe else None

    return make


def _npm() -> list[Path]:
    found = _ask(["npm", "config", "get", "cache"])
    return (
        _first(Path(found) / "_cacache")
        if found
        else _first(HOME / ".npm" / "_cacache", LOCALAPPDATA / "npm-cache" / "_cacache")
    )


def _pnpm() -> list[Path]:
    found = _ask(["pnpm", "store", "path"])
    if found:
        return _first(Path(found))
    return _first(HOME / "Library" / "pnpm" / "store", XDG_DATA / "pnpm" / "store", LOCALAPPDATA / "pnpm" / "store")


def _yarn() -> list[Path]:
    found = _ask(["yarn", "cache", "dir"])
    if found:
        return _first(Path(found))
    return _first(HOME / "Library" / "Caches" / "Yarn", XDG_CACHE / "yarn", LOCALAPPDATA / "Yarn" / "Cache")


def _uv() -> list[Path]:
    found = _ask(["uv", "cache", "dir"])
    return _first(Path(found)) if found else _first(XDG_CACHE / "uv", LOCALAPPDATA / "uv" / "cache")


def _go(var: str, default: Path) -> Callable[[], list[Path]]:
    def find() -> list[Path]:
        found = _ask(["go", "env", var])
        return _first(Path(found)) if found else _first(default)

    return find


def _brew() -> list[Path]:
    found = _ask(["brew", "--cache"])
    return _first(Path(found)) if found else []


def _pip() -> list[Path]:
    return _first(HOME / "Library" / "Caches" / "pip", XDG_CACHE / "pip", LOCALAPPDATA / "pip" / "Cache")


def _places(*paths: Path) -> Callable[[], list[Path]]:
    return lambda: [p for p in paths if p.is_dir()]


def _hf() -> list[Path]:
    hub = _env_path("HF_HOME", XDG_CACHE / "huggingface") / "hub"
    return [hub] if hub.is_dir() else []


KINDS: list[Kind] = [
    # 1. Project dependencies and builds, found under the folders the user chose.
    Kind(
        "node_modules",
        "project",
        "node_modules",
        "Packages npm, pnpm, Yarn or Bun installed for one JavaScript project.",
        "Run npm install (or pnpm, yarn, bun install) in the project.",
        names=("node_modules",),
    ),
    Kind(
        "js-build",
        "project",
        "JavaScript framework caches and builds",
        ".next, .nuxt, .svelte-kit, .parcel-cache, .turbo and .angular, next to a package.json.",
        "The next build or dev server makes them again.",
        names=(".next", ".nuxt", ".svelte-kit", ".parcel-cache", ".turbo", ".angular"),
        marker=has("package.json"),
    ),
    Kind(
        "venv",
        "project",
        "Python virtual environments",
        "Folders that contain pyvenv.cfg: .venv, venv and env, and other names with venv in them "
        "(.venv-dev) when the folder holds only the environment's own files.",
        "Make it again (uv sync, or python3 -m venv .venv and reinstall). Tools installed in it stop working until then.",
        names=VENV_NAMES,
        marker=is_venv,
    ),
    Kind(
        "pycache",
        "project",
        "Python caches",
        "__pycache__, .pytest_cache, .mypy_cache, .ruff_cache, .tox and .nox. Each one is small: choose Any size to see them.",
        "Python and the tools make them again when they run.",
        names=("__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", ".nox"),
    ),
    Kind(
        "rust-target",
        "project",
        "Rust and Maven target folders",
        "target/ next to a Cargo.toml (Rust) or a pom.xml (Maven).",
        "cargo build or mvn package makes it again.",
        names=("target",),
        marker=has("Cargo.toml", "pom.xml"),
    ),
    Kind(
        "gradle",
        "project",
        "Gradle builds",
        ".gradle/ and build/ next to a build.gradle or settings.gradle.",
        "The next Gradle build makes them again.",
        names=(".gradle", "build"),
        marker=has("build.gradle", "build.gradle.kts", "settings.gradle", "settings.gradle.kts"),
    ),
    Kind(
        "cmake-build",
        "project",
        "CMake and Zephyr (west) builds",
        "build/ and CLion's cmake-build-* folders that contain CMakeCache.txt, such as west build's build/.",
        "west build (or cmake) makes it again; the first build after takes longer.",
        names=("build",),
        prefixes=("cmake-build-",),
        marker=inside("CMakeCache.txt"),
    ),
    Kind(
        "pio",
        "project",
        "PlatformIO builds",
        ".pio/ next to a platformio.ini.",
        "pio run makes it again.",
        names=(".pio",),
        marker=has("platformio.ini"),
    ),
    Kind(
        "dist",
        "project",
        "dist folders",
        "dist/ next to a package.json or pyproject.toml. Off by default: some projects commit it.",
        "The project's build command makes it again.",
        default=False,
        names=("dist",),
        marker=has("package.json", "pyproject.toml"),
    ),
    Kind(
        "dart",
        "project",
        "Dart and Flutter tool folders",
        ".dart_tool/ next to a pubspec.yaml.",
        "dart pub get or flutter pub get makes it again.",
        names=(".dart_tool",),
        marker=has("pubspec.yaml"),
    ),
    Kind(
        "dotnet-obj",
        "project",
        ".NET obj folders",
        "obj/ next to a .csproj, .fsproj or .vbproj.",
        "dotnet restore or the next dotnet build makes it again.",
        names=("obj",),
        marker=has("*.csproj", "*.fsproj", "*.vbproj"),
    ),
    Kind(
        "dotnet-bin",
        "project",
        ".NET bin folders",
        "bin/ next to a .csproj, .fsproj or .vbproj, holding Debug or Release. Off by default: "
        "some projects keep other files in bin.",
        "The next dotnet build makes it again.",
        default=False,
        names=("bin",),
        marker=both(has("*.csproj", "*.fsproj", "*.vbproj"), holds_folder("Debug", "Release")),
    ),
    Kind(
        "playwright",
        "project",
        "Playwright test output",
        "test-results/ and playwright-report/ next to a playwright.config file.",
        "The next npx playwright test writes them again.",
        names=("test-results", "playwright-report"),
        marker=has(*(f"playwright.config.{x}" for x in ("ts", "js", "mjs", "cjs", "mts", "cts"))),
    ),
    Kind(
        "terraform",
        "project",
        "Terraform providers and modules",
        "providers/ and modules/ inside a .terraform folder next to .tf files: what terraform init downloaded. "
        "The rest of .terraform stays. Off by default: a backend can keep state at a path of your choosing, "
        "even in these folders; one holding a .tfstate file is never offered, but state under another name "
        "can't be told apart.",
        "terraform init downloads them again.",
        default=False,
        names=("providers", "modules"),
        marker=lambda folder: (
            folder.parent.name == ".terraform" and has("*.tf")(folder.parent) and not _holds_state(folder)
        ),
    ),
    Kind(
        "elixir",
        "project",
        "Elixir builds and dependencies",
        "_build/ and deps/ next to a mix.exs.",
        "mix deps.get and mix compile make them again.",
        names=("_build", "deps"),
        marker=has("mix.exs"),
    ),
    Kind(
        "haskell",
        "project",
        "Haskell builds",
        ".stack-work/ next to a stack.yaml, and dist-newstyle/ next to a .cabal or cabal.project.",
        "stack build or cabal build makes them again.",
        names=(".stack-work", "dist-newstyle"),
        marker=has("stack.yaml", "*.cabal", "cabal.project"),
    ),
    Kind(
        "zig",
        "project",
        "Zig caches and builds",
        ".zig-cache/, zig-cache/ and zig-out/ next to a build.zig.",
        "zig build makes them again.",
        names=(".zig-cache", "zig-cache", "zig-out"),
        marker=has("build.zig"),
    ),
    Kind(
        "pods",
        "project",
        "CocoaPods Pods folders",
        "Pods/ next to a Podfile. Off by default: some teams commit it.",
        "pod install makes it again.",
        default=False,
        names=("Pods",),
        marker=has("Podfile"),
    ),
    # 2. Per-project libraries.
    Kind(
        "doc-library",
        "library",
        "document-reader libraries",
        ".document-reader/ and the older .pdf-reader/ in a project: downloaded documents and their text.",
        "The document-reader skill downloads and indexes a document again when you ask about it.",
        names=(".document-reader", ".pdf-reader"),
    ),
    Kind(
        "self-ignoring",
        "library",
        "Folders that ignore themselves in Git",
        "Any folder whose own .gitignore holds only *: libraries and caches that tools keep in a project.",
        "The tool that made it makes it again; anything it downloaded is downloaded again.",
        default=False,
    ),
    # 3. Machine-wide caches, in fixed places.
    Kind(
        "npm",
        "cache",
        "npm cache",
        "Downloaded packages npm keeps for every project.",
        "npm downloads packages again when it needs them.",
        places=_npm,
        command=_cmd("npm", "cache", "clean", "--force"),
    ),
    Kind(
        "pnpm",
        "cache",
        "pnpm store",
        "Packages pnpm keeps for every project. Removes only packages no project uses.",
        "pnpm install downloads them again.",
        places=_pnpm,
        command=_cmd("pnpm", "store", "prune"),
    ),
    Kind(
        "yarn",
        "cache",
        "Yarn cache",
        "Downloaded packages Yarn keeps for every project.",
        "yarn install downloads them again.",
        places=_yarn,
        command=_cmd("yarn", "cache", "clean"),
    ),
    Kind(
        "bun",
        "cache",
        "Bun cache",
        "Downloaded packages Bun keeps for every project.",
        "bun install downloads them again.",
        places=_places(HOME / ".bun" / "install" / "cache"),
    ),
    Kind("pip", "cache", "pip cache", "Wheels and downloads pip keeps.", "pip downloads them again.", places=_pip),
    Kind(
        "uv",
        "cache",
        "uv cache",
        "Packages and Python builds uv keeps for every project.",
        "uv downloads them again; the first uv run after is slower.",
        places=_uv,
        command=_cmd("uv", "cache", "clean"),
    ),
    Kind(
        "go-build",
        "cache",
        "Go build cache",
        "Compiled Go packages.",
        "go build makes them again.",
        places=_go("GOCACHE", HOME / "Library" / "Caches" / "go-build" if MAC else XDG_CACHE / "go-build"),
        command=_cmd("go", "clean", "-cache"),
    ),
    Kind(
        "go-mod",
        "cache",
        "Go module cache",
        "Downloaded Go modules. Its files are read-only, so only go clean removes it.",
        "go downloads modules again.",
        places=_go("GOMODCACHE", HOME / "go" / "pkg" / "mod"),
        command=_cmd("go", "clean", "-modcache"),
    ),
    Kind(
        "cargo",
        "cache",
        "Cargo registry",
        "Crates Cargo downloaded (~/.cargo/registry and ~/.cargo/git).",
        "cargo downloads them again.",
        places=_places(HOME / ".cargo" / "registry", HOME / ".cargo" / "git"),
    ),
    Kind(
        "gradle-cache",
        "cache",
        "Gradle caches",
        "Dependencies and build caches Gradle keeps (~/.gradle/caches).",
        "Gradle downloads them again.",
        places=_places(HOME / ".gradle" / "caches"),
    ),
    Kind(
        "maven",
        "cache",
        "Maven repository",
        "Dependencies Maven downloaded (~/.m2/repository).",
        "Maven downloads them again.",
        places=_places(HOME / ".m2" / "repository"),
    ),
    Kind(
        "brew",
        "cache",
        "Homebrew cache",
        "Downloads Homebrew keeps. brew cleanup also removes old versions of what you installed.",
        "brew downloads them again if needed.",
        places=_brew,
        command=_cmd("brew", "cleanup", "--prune=all"),
    ),
    Kind(
        "node-gyp",
        "cache",
        "node-gyp and Playwright",
        "Node headers node-gyp downloads, and browsers Playwright downloads, one item each.",
        "They are downloaded again when a project needs them.",
        children=True,
        places=_places(
            HOME / "Library" / "Caches" / "node-gyp",
            XDG_CACHE / "node-gyp",
            LOCALAPPDATA / "node-gyp",
            HOME / "Library" / "Caches" / "ms-playwright",
            XDG_CACHE / "ms-playwright",
            LOCALAPPDATA / "ms-playwright",
        ),
    ),
    Kind(
        "derived-data",
        "cache",
        "Xcode DerivedData",
        "Xcode's build data, one item per project.",
        "Xcode makes it again on the next build.",
        children=True,
        places=_places(HOME / "Library" / "Developer" / "Xcode" / "DerivedData"),
    ),
    Kind(
        "device-support",
        "cache",
        "Xcode device support",
        "Symbols Xcode copied from each iPhone or iPad you connected.",
        "Xcode copies them again when the device is connected.",
        children=True,
        default=False,
        places=_places(HOME / "Library" / "Developer" / "Xcode" / "iOS DeviceSupport"),
    ),
    Kind(
        "hf",
        "cache",
        "Hugging Face models",
        "Models and datasets downloaded by Hugging Face tools, one item each.",
        "They are downloaded again when a program asks for them.",
        children=True,
        default=False,
        places=_hf,
    ),
    # 4. Containers and models, only through the tools' own commands.
    Kind(
        "images",
        "tool",
        "Container images",
        "Images kept by Docker, Podman or nerdctl. An image a container uses can't be removed.",
        "Pull or build the image again.",
        source="containers",
    ),
    Kind(
        "containers",
        "tool",
        "Stopped containers",
        "Containers that are not running. Their files and changes are lost.",
        "Run the image again; changes made inside the container are gone.",
        source="containers",
    ),
    Kind(
        "prune",
        "tool",
        "Unused container data",
        "system prune: everything unused when it runs: stopped containers, unused networks, dangling images, build cache, unused pods. Volumes and tagged images are kept.",
        "Build or pull again.",
        source="containers",
    ),
    Kind(
        "volumes",
        "tool",
        "Unused container volumes",
        "Volumes no container uses. Off by default: they hold data, such as databases.",
        "Nothing brings the data back.",
        default=False,
        source="containers",
        warn="Volumes hold data such as databases. Removing one loses that data for good.",
    ),
    Kind(
        "ollama",
        "tool",
        "Ollama models",
        "Models Ollama downloaded.",
        "ollama pull downloads the model again.",
        default=False,
        source="ollama",
    ),
]

BY_ID = {k.id: k for k in KINDS}
NAME_KINDS: dict[str, list[Kind]] = {}
NAME_PREFIXES: list[tuple[str, Kind]] = []
for _k in KINDS:
    for _n in _k.names:
        NAME_KINDS.setdefault(_n, []).append(_k)
    NAME_PREFIXES += [(_p, _k) for _p in _k.prefixes]

GROUPS = {
    "project": (
        "Project dependencies and builds",
        "Found inside the folders you choose. Each project can make them again.",
    ),
    "library": ("Per-project libraries", "Folders tools keep in a project for their own use."),
    "cache": (
        "Caches shared by every project",
        "In fixed places in your home folder, whatever folders you choose above. Removed with the tool's own command where it has one.",
    ),
    "tool": (
        "Containers and models",
        "Asked from Docker, Podman, nerdctl and Ollama, and removed only with their own commands. A tool that isn't running is skipped.",
    ),
}


def match(folder: Path, enabled: set[str]) -> Kind | None:
    """The enabled kind a folder found by name belongs to, checking markers."""
    name = folder.name
    candidates = NAME_KINDS.get(name, []) + [k for p, k in NAME_PREFIXES if name.startswith(p) and name != p]
    for kind in candidates:
        if kind.id in enabled and (kind.marker is None or kind.marker(folder)):
            return kind
    return None


def still_is(folder: Path, kind: Kind) -> bool:
    """Whether a folder found as `kind` still is one, checked again before it is removed."""
    if kind.id == "venv":
        return is_venv(folder)  # found by name, or by what it holds
    return match(folder, {kind.id}) is kind


def describe() -> list[dict]:
    """The kinds as the page shows them."""
    return [
        {
            "id": k.id,
            "group": k.group,
            "label": k.label,
            "hint": k.hint,
            "restore": k.restore,
            "default": k.default,
            "names": list(k.names),
        }
        for k in KINDS
    ]

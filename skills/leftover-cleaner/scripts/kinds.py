"""The kinds of leftovers: how each is recognised, where it lives and how it is removed.

Three ways to find one:
- by folder name under the folders the user chose (`names`), checked with `marker` when a name alone is not enough;
- in fixed places such as `~/.npm` (`places`), removed with the tool's own command when it has one (`command`);
- by asking a tool (`source`: Docker, Podman, nerdctl, Ollama), removed only with that tool's own command.
"""

from __future__ import annotations

import os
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
    """Marker: one of these files is next to the matched folder (in its parent)."""

    def check(folder: Path) -> bool:
        return any((folder.parent / n).exists() for n in names)

    return check


def inside(*names: str) -> Callable[[Path], bool]:
    """Marker: one of these files is inside the matched folder."""

    def check(folder: Path) -> bool:
        return any((folder / n).exists() for n in names)

    return check


def self_ignoring(folder: Path) -> bool:
    """The folder's own .gitignore holds only `*`: tools that make a library or cache folder write that."""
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
        ".venv, venv or env folders that contain pyvenv.cfg.",
        "Make it again (uv sync, or python3 -m venv .venv and reinstall). Tools installed in it stop working until then.",
        names=(".venv", "venv", "env"),
        marker=inside("pyvenv.cfg"),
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
        "build folders that contain CMakeCache.txt, such as west build's build/.",
        "west build (or cmake) makes it again; the first build after takes longer.",
        names=("build", "cmake-build-debug", "cmake-build-release"),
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
for _k in KINDS:
    for _n in _k.names:
        NAME_KINDS.setdefault(_n, []).append(_k)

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
    for kind in NAME_KINDS.get(folder.name, []):
        if kind.id in enabled and (kind.marker is None or kind.marker(folder)):
            return kind
    return None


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

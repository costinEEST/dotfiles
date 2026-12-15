#!/usr/bin/env python3
"""Build a throwaway tree of leftovers (and look-alikes that must not match) for tests and for trying the page.

python3 -I make_fixture.py <empty or new folder>
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def blob(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(os.urandom(size))  # random, so APFS compression and clones don't shrink it


def build(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        raise SystemExit(f"{root} isn't empty")
    web = root / "web app"  # a space in the name
    (web / "package.json").parent.mkdir(parents=True)
    (web / "package.json").write_text("{}")
    blob(web / "node_modules" / "left-pad" / "index.js", 2_000_000)
    blob(web / "node_modules" / "left-pad" / "node_modules" / "nested" / "x.js", 500_000)  # counted in the outer one
    blob(web / ".next" / "cache" / "a.bin", 300_000)
    (web / "node_modules" / "home-link").symlink_to(Path.home())  # must not be followed
    (web / "src").mkdir()
    (web / "src" / "node_modules").write_text("a file named node_modules, not a folder")

    rust = root / "rüst crate"  # non-ASCII
    (rust).mkdir()
    (rust / "Cargo.toml").write_text("[package]\nname='x'\n")
    blob(rust / "target" / "debug" / "x", 3_000_000)
    os.link(rust / "target" / "debug" / "x", rust / "target" / "debug" / "x-hardlink")  # counted once

    notes = root / "notes"
    blob(notes / "target" / "keep.txt", 100_000)  # no Cargo.toml or pom.xml: not a leftover

    py = root / "py"
    (py / ".venv").mkdir(parents=True)
    (py / ".venv" / "pyvenv.cfg").write_text("home = /usr/bin\n")
    blob(py / ".venv" / "lib" / "site-packages" / "pkg" / "m.py", 1_500_000)
    blob(py / "venv" / "not-a-venv.txt", 10_000)  # no pyvenv.cfg: not a leftover
    blob(py / "pkg" / "__pycache__" / "m.cpython-313.pyc", 20_000)

    fw = root / "watch"
    blob(fw / "build" / "CMakeCache.txt", 1_000)
    blob(fw / "build" / "zephyr" / "zephyr.elf", 1_200_000)

    blob(root / "paper" / ".document-reader" / "docs" / "a.txt", 400_000)
    blob(root / "paper" / ".pdf-reader" / "old.txt", 200_000)
    lib = root / "tool-lib"
    blob(lib / ".mytool" / "data.bin", 250_000)
    (lib / ".mytool" / ".gitignore").write_text("# made by mytool\n*\n")

    blob(root / "project" / ".git" / "objects" / "node_modules" / "x", 10_000)  # inside .git: never touched
    blob(root / "project" / "coverage" / "lcov.info", 50_000)  # found only by a pattern
    blob(root / "Some.app" / "Contents" / "node_modules" / "x.js", 10_000)  # inside an app: never touched
    lines = root / "line\nbreak"  # a newline in a name
    blob(lines / "node_modules" / "y.js", 10_000)
    return root


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    print(build(Path(sys.argv[1])))

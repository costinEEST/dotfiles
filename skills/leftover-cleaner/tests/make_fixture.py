#!/usr/bin/env python3
"""Build a throwaway tree of leftovers (and look-alikes that must not match) for tests and for trying the page.

python3 -I make_fixture.py <empty or new folder>
"""

from __future__ import annotations

import base64
import hashlib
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

    venv = py / ".venv-dev"  # any name: known by what it holds
    (venv / "pyvenv.cfg").parent.mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text("home = /usr/bin\n")
    blob(venv / "bin" / "python3.13", 10_000)
    (venv / "bin" / "python").symlink_to("python3.13")
    (venv / "bin" / "activate").write_text("# made by venv\n")
    (venv / "bin" / "ruff").write_text(f"#!{venv}/bin/python\nimport ruff\n")  # what pip writes
    blob(venv / "lib" / "python3.13" / "site-packages" / "m.py", 20_000)
    (venv / "share" / "man" / "man1").mkdir(parents=True)
    page = b".TH ruff 1\n"
    (venv / "share" / "man" / "man1" / "ruff.1").write_bytes(page)  # a package's data file
    info = venv / "lib" / "python3.13" / "site-packages" / "ruff-0.1.dist-info"
    info.mkdir()
    digest = base64.urlsafe_b64encode(hashlib.sha256(page).digest()).rstrip(b"=").decode()
    (info / "RECORD").write_text(
        f"../../../share/man/man1/ruff.1,sha256={digest},{len(page)}\nruff-0.1.dist-info/RECORD,,\n"
    )
    in_place = root / "in-place"  # python3 -m venv . in a project: the project's own files too
    (in_place / "pyvenv.cfg").parent.mkdir(parents=True)
    (in_place / "pyvenv.cfg").write_text("home = /usr/bin\n")
    blob(in_place / "bin" / "python", 10_000)
    (in_place / "app.py").write_text("print('mine')\n")
    deploy = root / "deploy"  # a project with its own bin/, made into a venv in place: never offered
    (deploy / "pyvenv.cfg").parent.mkdir(parents=True)
    (deploy / "pyvenv.cfg").write_text("home = /usr/bin\n")
    blob(deploy / "bin" / "python3.13", 10_000)
    (deploy / "bin" / "deploy").write_text("#!/bin/sh\nrsync -a . server:\n")
    (deploy / "lib" / "python3.13" / "site-packages").mkdir(parents=True)
    (py / "cfg-folder" / "pyvenv.cfg").mkdir(parents=True)  # a folder named pyvenv.cfg: not a venv
    (py / "cfg-folder" / "bin").mkdir()

    def project(folder: str, marker: str, *leftovers: str) -> None:
        (root / folder).mkdir(parents=True, exist_ok=True)
        (root / folder / marker).write_text("x")
        for left in leftovers:
            blob(root / folder / left / "x.bin", 30_000)

    project("flutter app", "pubspec.yaml", ".dart_tool")
    project("dotnet", "App.csproj", "obj", "bin/Debug")
    project("e2e", "playwright.config.ts", "test-results", "playwright-report")
    project("infra", "main.tf", ".terraform/providers", ".terraform/modules", ".terraform/local-state")
    (root / "infra" / ".terraform" / "local-state" / "terraform.tfstate").write_text("{}")  # state: stays
    (root / "infra" / ".terraform" / "terraform.tfstate").write_text("{}")  # backend settings: stay
    project("infra-state", "main.tf", ".terraform/modules")
    (root / "infra-state" / ".terraform" / "modules" / "custom.tfstate").write_text("{}")  # state put here
    project("elixir", "mix.exs", "_build", "deps")
    project("stack", "stack.yaml", ".stack-work")
    project("cabal", "pkg.cabal", "dist-newstyle")
    project("zig", "build.zig", ".zig-cache", "zig-out/bin")
    project("clion", "CMakeLists.txt", "cmake-build-relwithdebinfo")
    (root / "clion" / "cmake-build-relwithdebinfo" / "CMakeCache.txt").write_text("x")
    project("ios", "Podfile", "Pods")
    # Same names with no project file next to them: not leftovers.
    project("plain", "README.md", "obj", "bin/Debug", "deps", "test-results", "_build", "Pods", "zig-out", "modules")
    project("plain-tf", "main.tf", "modules", "providers")  # next to .tf, but not inside .terraform
    project("clion-ish", "README.md", "cmake-build-notes")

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

---
name: leftover-cleaner
description: Find and remove development leftovers to free disk space, from an accessible page in the browser. Use when the user wants to free disk space or clean up node_modules, Python virtual environments, __pycache__, build and tool folders (Rust target, Gradle, CMake or Zephyr west build, .NET obj, Flutter .dart_tool, Terraform providers, Elixir, Haskell, Zig, Playwright test output), package caches (npm, pnpm, Yarn, uv, pip, Go, Cargo, Homebrew), Xcode DerivedData, Docker, Podman or nerdctl images, containers and volumes, Ollama models, or per-project tool folders such as .document-reader. Also to ask how much space these take, or what fills the disk or a folder. Works on macOS, Linux and Windows.
---

# Removing development leftovers

The user chooses and removes on a local page; you start it and report. `scripts/leftovers.py` is in the folder this
SKILL.md was loaded from. Run it by that full path, from any folder, with `python3 -I` (Windows: `py -3 -I`); below,
`leftovers.py` stands for `<this skill's folder>/scripts/leftovers.py`. It needs only Python 3.9 or later.

## Steps

1. **Start the page:** `python3 -I leftovers.py serve`. It starts a server on 127.0.0.1 in the background, opens the
   page in the default browser and prints its address. Give the user that address, in case no browser opened.
   - **Codex:** the sandbox can't open a port, write to the Trash or reach Podman's socket. Ask the user to approve
     running this one command outside the sandbox (escalated permissions). Nothing else needs that.

   To fill in the form, add options: `--root DIR` and `--skip DIR` (repeat them), `--kind ID` (ticks only these; see
   `kinds`), `--pattern NAME`, `--min-size any|1MB|10MB|100MB|1GB`, `--min-age 0|30|90|365`. Use them when the user
   names folders or kinds. They only fill in the form: the user still presses Scan and confirms each removal. A
   relative folder counts from the folder you run `serve` in. `serve` refuses what the form would refuse (a missing
   folder, a system folder, a leftover's name such as `node_modules` given as `--root`) and says why. `--no-browser`
   only prints the address; `--port N` picks the port. Example:
   `python3 -I leftovers.py serve --root ~/Desktop/github --kind node_modules --kind venv --min-size 100MB`.

2. **The user works on the page:** where to look (the home folder, or folders they type), which kinds, a minimum size
   or age; then the scan, the results grouped by kind, and removal after a confirmation dialog. Wait. Don't ask them
   to tell you what to remove.
3. **When they say they're done** (or pressed Finish): `python3 -I leftovers.py report` prints what this session
   removed. Summarise it. If anything went to the Trash or Recycle Bin, say the space is freed only when they empty
   it. `report --all` covers every session.
4. If they leave without Finish: `python3 -I leftovers.py stop`. The server also stops by itself after 30 minutes
   without use. `status` says whether it is running.

**Questions without removing** ("how big are my node_modules?"): `python3 -I leftovers.py scan` only reads. It takes
`--root FOLDER`, `--skip FOLDER`, `--kind ID` (repeat; `leftovers.py kinds` lists them), `--pattern NAME`,
`--min-size BYTES`, `--min-age DAYS` and `--json`. Without `--root` it scans the home folder (about 10 s, a minute on a
cold disk).

## When leftovers don't explain a full disk

Use this when the user asks what fills the disk, or a scan finds much less than they need to free. It only reads:

1. `python3 -I disk_usage.py --list FOLDER` (same folder as `leftovers.py`) prints the biggest files and folders
   directly in FOLDER. Start at the home folder, then run it on the biggest one, and so on down. `/` can take minutes
   (Windows: `C:\`), so run it only when the home folder doesn't explain it, in the background.
2. `python3 -I disk_usage.py --deleted` (macOS, Linux) lists deleted files that a running program keeps open. Use it
   when the disk is fuller than its folders add up to. Quitting the program frees them; leave that to the user.
3. Tell the user what you found. Something that is a kind of leftover: start the page. Anything else is theirs to
   remove. To let them look around themselves, give them `disk-usage FOLDER` (the shell function, if they have it) or
   `python3 -I <full path>/disk_usage.py FOLDER` to run **in their own terminal**: it opens ncdu or gdu when installed,
   which you can't drive. Warn them that `d` there deletes for good, not to the Trash, and without this skill's checks.

## Rules

- **Only the user removes, by clicking on the page.** Don't remove leftovers yourself (no `rm`, `trash`,
  `docker rm`, `ollama rm`, `npm cache clean`), and don't call the page's API. If they ask you to remove something,
  start the page. The server refuses requests that don't come from the page.
- **What the page refuses**, checked again just before each removal: system folders, the home folder and its own
  folders (Desktop, Documents, Library...), the folders chosen for the scan themselves, anything outside them (the
  shared caches in their fixed places are the exception), symbolic links, `.git`, app bundles, and anything that
  changed since the scan (a folder above it became a link, or the file that marked it, such as `Cargo.toml`, is gone).
  The scan doesn't enter another disk or a bind mount, and Delete permanently refuses a folder that is or holds one.
- **How things are removed:** files and folders go to the Trash (Recycle Bin on Windows) unless the user chooses
  Delete permanently, which needs a second tick. Caches with an index (npm, pnpm, Yarn, uv, Go, Homebrew) are cleaned
  with their own command; Docker, Podman, nerdctl and Ollama only with theirs (`image rm`, `container rm`,
  `volume rm`, `system prune`, `ollama rm`). Running containers and volumes in use can't be selected. A tool that
  isn't running is skipped with a note; don't start it unless the user asks.
- A scan of the home folder skips Library, Applications, `~/go` and hidden folders in the home folder (`~/.nvm`,
  `~/.vscode`, `~/.cache`...): installed tools keep node_modules and environments of their own there.
- Every removal is logged (`report` reads it): `~/Library/Logs/leftover-cleaner/` on macOS, `$XDG_STATE_HOME` or
  `~/.local/state/leftover-cleaner/` on Linux, `%LOCALAPPDATA%\leftover-cleaner\` on Windows.
- **Testing a change to the skill:** from the skill folder, `python3 -I -m unittest discover -s tests` (Windows:
  `py -3 -I -m unittest discover -s tests`). `-I` ignores Python's environment variables and the user's own packages;
  `discover -s tests` runs every test in `tests`. It works only in temporary folders. The skill hasn't been run on
  Windows yet: elsewhere the tests imitate its file listings and use symlinks for junctions (folder links), and on
  Windows they make real junctions, so run them there before relying on it. `python3 -I tests/make_fixture.py <new folder>`
  builds a tree to try the page on. Never try removals on the user's real folders without asking.

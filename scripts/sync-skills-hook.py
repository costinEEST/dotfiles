#!/usr/bin/env python3
"""The sync-skills rule as a SessionStart hook: Claude Code or Codex runs it instead of the model.

    python3 sync-skills-hook.py run [claude|codex]   the hook itself (the agent runs it; default claude)
    python3 sync-skills-hook.py install [--dry-run]  Claude Code: add the hook to settings.json and
                                                     remove the rule's block from CLAUDE.md
    python3 sync-skills-hook.py install codex RULE [--dry-run]
                                                     Codex: add the hook to hooks.json and install the
                                                     rule file RULE in AGENTS.md, unless you removed it

`run` converts the other agents' skills of the project for the agent with this folder's
convert-skill.py (no download). The project is the Git root of the folder the session started in.
It prints nothing unless something happened: a skill added or refreshed, one that differs, a
warning or an error. What it prints is JSON that the agent shows the user (systemMessage) and
gives the model (additionalContext).

Codex runs a hook only after you trust it in /hooks, so its rule stays as a fallback. Once the
hook works, delete the rule's block from AGENTS.md: `install codex` then leaves it out.

Python 3.9+, standard library only. Kiro keeps the rule (sync-skills-rule.md).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONVERTER = HERE / "convert-skill.py"
SKILL_FOLDERS = (".agents/skills", ".claude/skills", ".kiro/skills")
# Status words of convert-skill.py worth telling about; "unchanged", "kept" and "skip" are not.
NEWS = ("link", "relink", "create", "overwrite", "update", "differs", "conflict")
RULE = "sync-skills-rule"
MARK = "sync-skills-hook.py"
AGENTS = {"claude": "Claude Code", "codex": "Codex"}
BLOCK = re.compile(
    r"\n*<!-- BEGIN converted-rule: " + RULE + r"(?: [^\n]*)? -->.*?<!-- END converted-rule: " + RULE + r" -->\n*",
    re.DOTALL,
)


def config_dir(agent: str) -> Path:
    if agent == "codex":
        return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def project_root(start: Path) -> Path:
    """The Git root of start, or start itself outside Git, so a session opened in a sub-folder
    still finds the project's skill folders."""
    try:
        done = subprocess.run(
            ["git", "-C", str(start), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return start
    top = done.stdout.strip()
    return Path(top).resolve() if done.returncode == 0 and top else start


def run(agent: str) -> int:
    # Claude Code names the project folder; Codex runs the hook in the session's folder. Only
    # Claude Code's hook reads CLAUDE_PROJECT_DIR: a Codex started from Claude Code inherits it.
    folder = os.environ.get("CLAUDE_PROJECT_DIR") if agent == "claude" else None
    start = Path(folder or os.getcwd()).resolve()
    project = project_root(start)
    # The home folder holds the user-level skill folders, not a project's.
    if project == Path.home().resolve() or not any((project / f).is_dir() for f in SKILL_FOLDERS):
        return 0
    try:
        done = subprocess.run(
            [sys.executable, str(CONVERTER), "--sync", str(project), "--target", agent],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        lines = (done.stdout + done.stderr).splitlines()
        failed = done.returncode != 0
    except (OSError, subprocess.TimeoutExpired) as e:
        lines, failed = [f"error: {e}"], True

    news = [
        line.replace(str(project) + os.sep, "")
        for line in lines
        if line.split(" ", 1)[0] in NEWS or line.startswith(("warning:", "error:", "curl:"))
    ]
    # A skill that differs stays that way, so on its own it is no news; like the rule, which
    # skips the command once every skill name exists, say nothing then.
    if not failed and all(line.startswith("differs") for line in news):
        return 0
    own = {"claude": ".claude/skills", "codex": ".agents/skills"}[agent]
    if failed:
        news = news or lines[-5:]
        head = "convert-skill.py --sync failed; the other agents' skills were not converted:"
    else:
        head = f"convert-skill.py --sync made other agents' skills of this project available to {AGENTS[agent]}:"
    notes = []
    if any(line.startswith("differs") for line in news):
        notes.append(f"A skill marked differs already exists in {own} with another SKILL.md; it was left as is.")
    if not failed:
        notes.append("A skill added now may load only in the next session; until then, read its SKILL.md directly.")
    message = "\n".join([head, *news, *notes])
    print(
        json.dumps(
            {
                "systemMessage": message,
                "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": message},
            }
        )
    )
    return 0


def write_atomic(path: Path, text: str) -> None:
    """Write text to path so that an interrupted write leaves the old file whole: write a
    temporary file next to it, then rename it over the old one. A link is followed, so the file
    it points to changes and the link stays; the file keeps its permissions."""
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = path.stat().st_mode & 0o7777
    except FileNotFoundError:
        mask = os.umask(0)
        os.umask(mask)
        mode = 0o666 & ~mask
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def say(status: str, path: Path, what: str) -> None:
    home = str(Path.home())
    shown = "~" + str(path)[len(home) :] if str(path).startswith(home) else str(path)
    print(f"{status:<8} {shown} ({what})")


def add_hook(path: Path, agent: str, dry: bool) -> str | None:
    """Add or update the SessionStart hook in a JSON file of the form {"hooks": {...}}, which
    Claude Code's settings.json and Codex's hooks.json share. Returns the status word, or None
    when the file cannot be used."""
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError, ValueError) as e:
        print(f"error: cannot read {path}: {e}; the hook was not added", file=sys.stderr)
        return None
    if not isinstance(data, dict):
        print(f"error: {path} is not a JSON object; the hook was not added", file=sys.stderr)
        return None

    command = f"python3 {shlex.quote(str(HERE / MARK))} run"
    if agent != "claude":
        command += f" {agent}"
    entries = data.setdefault("hooks", {}).setdefault("SessionStart", [])
    ours = [h for e in entries for h in e.get("hooks", []) if MARK in h.get("command", "")]
    if ours and all(h["command"] == command for h in ours):
        status = "ok"
    else:
        status = ("would " if dry else "") + ("update" if ours else "add")
        for h in ours:
            h["command"] = command
        if not ours:
            entries.append({"matcher": "startup", "hooks": [{"type": "command", "command": command, "timeout": 60}]})
        if not dry:
            write_atomic(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    say(status, path, "SessionStart hook")
    return status


def has_hook(path: Path) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        entries = data["hooks"]["SessionStart"]
        return any(MARK in h.get("command", "") for e in entries for h in e.get("hooks", []))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def install_claude(dry: bool) -> int:
    conf = config_dir("claude")
    if add_hook(conf / "settings.json", "claude", dry) is None:
        return 1
    # The hook replaces the rule for Claude Code: drop the rule's block that convert-skill.py wrote.
    memory = conf / "CLAUDE.md"
    text = memory.read_text(encoding="utf-8") if memory.exists() else ""
    if BLOCK.search(text):
        rest = BLOCK.sub("\n\n", text).strip()
        if not dry:
            if rest:
                write_atomic(memory, rest + "\n")
            else:
                memory.unlink()
        what = f"{RULE} block" + ("" if rest else ", the file's only content")
        say(("would " if dry else "") + "remove", memory, what)
    return 0


def install_codex(rule: Path, dry: bool) -> int:
    conf = config_dir("codex")
    hooks, memory = conf / "hooks.json", conf / "AGENTS.md"
    # The rule is installed first and the hook only once it is in place, so a hook without the
    # rule means you removed the rule once the hook worked: keep it out. Delete the hook too, and
    # the next run adds both again.
    text = memory.read_text(encoding="utf-8") if memory.exists() else ""
    if has_hook(hooks) and not BLOCK.search(text):
        say("skip", memory, f"{RULE} block: you removed it, the hook does its work")
    else:
        sys.stdout.flush()  # before the converter's own lines
        cmd = [sys.executable, str(CONVERTER), "--global", "--target", "codex", "--as", "rule", str(rule)]
        done = subprocess.run([*cmd, "--dry-run"] if dry else cmd, check=False)
        if done.returncode != 0:
            print(f"error: the {RULE} block was not installed, so neither was the hook", file=sys.stderr)
            return done.returncode
    status = add_hook(hooks, "codex", dry)
    if status is None:
        return 1
    if status != "ok":
        print("         Codex runs it only once you trust it: /hooks in Codex, or Settings > Hooks in the app.")
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["run"] and len(argv) <= 2 and (argv[1:] or ["claude"])[0] in AGENTS:
        return run((argv[1:] or ["claude"])[0])
    args = [a for a in argv if a != "--dry-run"]
    dry = len(args) < len(argv)
    if args == ["install"]:
        return install_claude(dry)
    if len(args) == 3 and args[:2] == ["install", "codex"]:
        return install_codex(Path(args[2]), dry)
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

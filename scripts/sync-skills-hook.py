#!/usr/bin/env python3
"""Claude Code's SessionStart hook: the sync-skills rule, run by Claude Code instead of the model.

    python3 sync-skills-hook.py run                 the hook itself (Claude Code runs it)
    python3 sync-skills-hook.py install [--dry-run] add the hook to settings.json and remove the
                                                    rule's block from CLAUDE.md (install.sh --skills)

`run` converts the other agents' skills of the project for Claude Code with this folder's
convert-skill.py (no download). It prints nothing unless something happened: a skill added or
refreshed, one that differs, a warning or an error. What it prints is JSON that Claude Code shows
the user (systemMessage) and gives the model (additionalContext).

Python 3.9+, standard library only. Codex and Kiro keep the rule (sync-skills-rule.md).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONVERTER = HERE / "convert-skill.py"
SKILL_FOLDERS = (".agents/skills", ".claude/skills", ".kiro/skills")
# Status words of convert-skill.py worth telling about; "unchanged", "kept" and "skip" are not.
NEWS = ("link", "relink", "create", "overwrite", "update", "differs", "conflict")
RULE = "sync-skills-rule"
MARK = "sync-skills-hook.py"


def config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def run() -> int:
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    # The home folder holds the user-level skill folders, not a project's.
    if project == Path.home().resolve() or not any((project / f).is_dir() for f in SKILL_FOLDERS):
        return 0
    try:
        done = subprocess.run(
            [sys.executable, str(CONVERTER), "--sync", str(project), "--target", "claude"],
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
    if failed:
        news = news or lines[-5:]
        head = "convert-skill.py --sync failed; the other agents' skills were not converted:"
    else:
        head = "convert-skill.py --sync made other agents' skills of this project available to Claude Code:"
    notes = []
    if any(line.startswith("differs") for line in news):
        notes.append(
            "A skill marked differs already exists in .claude/skills with another SKILL.md; it was left as is."
        )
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


def say(status: str, path: Path, what: str) -> None:
    home = str(Path.home())
    shown = "~" + str(path)[len(home) :] if str(path).startswith(home) else str(path)
    print(f"{status:<8} {shown} ({what})")


def install(dry: bool) -> int:
    conf = config_dir()
    would = "would " if dry else ""

    settings_path = conf / "settings.json"
    try:
        settings = json.loads(settings_path.read_text(encoding="utf-8")) if settings_path.exists() else {}
    except (OSError, ValueError) as e:
        print(f"error: cannot read {settings_path}: {e}; the hook was not added", file=sys.stderr)
        return 1
    if not isinstance(settings, dict):
        print(f"error: {settings_path} is not a JSON object; the hook was not added", file=sys.stderr)
        return 1

    command = f"python3 {shlex.quote(str(HERE / MARK))} run"
    entries = settings.setdefault("hooks", {}).setdefault("SessionStart", [])
    ours = [h for e in entries for h in e.get("hooks", []) if MARK in h.get("command", "")]
    if ours and all(h["command"] == command for h in ours):
        status = "ok"
    else:
        status = would + ("update" if ours else "add")
        for h in ours:
            h["command"] = command
        if not ours:
            entries.append({"matcher": "startup", "hooks": [{"type": "command", "command": command, "timeout": 60}]})
        if not dry:
            conf.mkdir(parents=True, exist_ok=True)
            settings_path.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    say(status, settings_path, "SessionStart hook")

    # The hook replaces the rule for Claude Code: drop the rule's block that convert-skill.py wrote.
    memory = conf / "CLAUDE.md"
    text = memory.read_text(encoding="utf-8") if memory.exists() else ""
    block = re.compile(
        r"\n*<!-- BEGIN converted-rule: " + RULE + r"(?: [^\n]*)? -->.*?<!-- END converted-rule: " + RULE + r" -->\n*",
        re.DOTALL,
    )
    if block.search(text):
        rest = block.sub("\n\n", text).strip()
        if not dry:
            if rest:
                memory.write_text(rest + "\n", encoding="utf-8")
            else:
                memory.unlink()
        say(would + "remove", memory, f"{RULE} block" + ("" if rest else ", the file's only content"))
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["run"]:
        return run()
    if argv[:1] == ["install"] and set(argv[1:]) <= {"--dry-run"}:
        return install("--dry-run" in argv)
    print(__doc__.split("\n\n")[1], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

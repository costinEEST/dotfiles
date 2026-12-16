"""Tests for sync-skills-hook.py. They work only in temporary folders, with HOME,
CLAUDE_CONFIG_DIR and CODEX_HOME pointing there.

    python3 -I -m unittest discover -s scripts/tests
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "sync-skills-hook.py"
RULE = Path(__file__).resolve().parent.parent / "sync-skills-rule.md"
SKILL = "---\nname: demo\ndescription: A demo skill for the tests.\n---\n\nSay hello.\n"


class HookTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "GIT_DIR")}
        self.env.update(
            HOME=str(self.home),
            CLAUDE_CONFIG_DIR=str(self.home / ".claude"),
            CODEX_HOME=str(self.home / ".codex"),
        )

    def hook(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-I", str(HOOK), *args],
            cwd=cwd or self.tmp,
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def project(self, skills: str) -> Path:
        root = self.tmp / "project"
        (root / skills / "demo").mkdir(parents=True)
        (root / skills / "demo" / "SKILL.md").write_text(SKILL, encoding="utf-8")
        (root / "src" / "deep").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(root)], check=True, env=self.env)
        return root

    def test_run_from_a_subfolder_finds_the_git_root(self) -> None:
        root = self.project(".agents/skills")
        done = self.hook("run", cwd=root / "src" / "deep")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((root / ".claude/skills/demo/SKILL.md").exists())
        self.assertFalse((root / "src/deep/.claude").exists())
        out = json.loads(done.stdout)
        self.assertIn("Claude Code", out["systemMessage"])
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "SessionStart")
        # A second session has nothing new to say.
        self.assertEqual(self.hook("run", cwd=root / "src").stdout, "")

    def test_run_codex_converts_for_codex(self) -> None:
        root = self.project(".claude/skills")
        done = self.hook("run", "codex", cwd=root / "src")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((root / ".agents/skills/demo/SKILL.md").exists())
        self.assertIn("available to Codex", json.loads(done.stdout)["systemMessage"])

    def test_run_codex_ignores_claude_project_dir(self) -> None:
        root = self.project(".claude/skills")
        other = self.tmp / "claude-project"
        (other / ".claude/skills/demo").mkdir(parents=True)
        (other / ".claude/skills/demo/SKILL.md").write_text(SKILL, encoding="utf-8")
        self.env["CLAUDE_PROJECT_DIR"] = str(other)
        self.assertEqual(self.hook("run", "codex", cwd=root / "src").returncode, 0)
        self.assertTrue((root / ".agents/skills/demo/SKILL.md").exists())
        self.assertFalse((other / ".agents").exists())

    def test_run_outside_git_uses_the_folder(self) -> None:
        folder = self.tmp / "plain"
        (folder / ".agents/skills/demo").mkdir(parents=True)
        (folder / ".agents/skills/demo/SKILL.md").write_text(SKILL, encoding="utf-8")
        self.env["GIT_CEILING_DIRECTORIES"] = str(self.tmp)
        self.assertEqual(self.hook("run", cwd=folder).returncode, 0)
        self.assertTrue((folder / ".claude/skills/demo/SKILL.md").exists())

    def test_install_codex_keeps_the_rule_until_you_remove_it(self) -> None:
        codex = self.home / ".codex"
        dry = self.hook("install", "codex", str(RULE), "--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertFalse(codex.exists())

        first = self.hook("install", "codex", str(RULE))
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("trust it", first.stdout)
        entries = json.loads((codex / "hooks.json").read_text())["hooks"]["SessionStart"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["matcher"], "startup")
        self.assertTrue(entries[0]["hooks"][0]["command"].endswith(" run codex"))
        self.assertIn("converted-rule: sync-skills-rule", (codex / "AGENTS.md").read_text())

        again = self.hook("install", "codex", str(RULE))
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertNotIn("trust it", again.stdout)
        self.assertEqual(len(json.loads((codex / "hooks.json").read_text())["hooks"]["SessionStart"]), 1)

        # Once you delete the rule's block, a later run leaves it out.
        (codex / "AGENTS.md").write_text("# Mine\n", encoding="utf-8")
        after = self.hook("install", "codex", str(RULE))
        self.assertEqual(after.returncode, 0, after.stderr)
        self.assertIn("skip", after.stdout)
        self.assertEqual((codex / "AGENTS.md").read_text(), "# Mine\n")

    def test_install_codex_adds_no_hook_when_the_rule_fails(self) -> None:
        codex = self.home / ".codex"
        failed = self.hook("install", "codex", str(self.tmp / "missing-rule.md"))
        self.assertNotEqual(failed.returncode, 0)
        self.assertFalse((codex / "hooks.json").exists())
        # So the next run does not take the missing rule for one you removed.
        done = self.hook("install", "codex", str(RULE))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((codex / "hooks.json").exists())
        self.assertIn("converted-rule: sync-skills-rule", (codex / "AGENTS.md").read_text())

    def test_install_keeps_the_file_its_link_mode_and_other_settings(self) -> None:
        claude = self.home / ".claude"
        claude.mkdir()
        real = self.tmp / "settings.json"
        real.write_text('{"theme": "dark", "hooks": {"Stop": [{"hooks": []}]}}\n', encoding="utf-8")
        real.chmod(0o600)
        (claude / "settings.json").symlink_to(real)
        done = self.hook("install")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((claude / "settings.json").is_symlink())
        self.assertEqual(real.stat().st_mode & 0o777, 0o600)
        data = json.loads(real.read_text())
        self.assertEqual(data["theme"], "dark")
        self.assertIn("Stop", data["hooks"])
        self.assertIn("SessionStart", data["hooks"])
        self.assertEqual([p.name for p in self.tmp.iterdir() if p.name.endswith(".tmp")], [])

    def test_install_claude_removes_the_rule(self) -> None:
        claude = self.home / ".claude"
        claude.mkdir()
        (claude / "CLAUDE.md").write_text(
            "# Mine\n\n<!-- BEGIN converted-rule: sync-skills-rule -->\nx\n<!-- END converted-rule: sync-skills-rule -->\n",
            encoding="utf-8",
        )
        done = self.hook("install")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual((claude / "CLAUDE.md").read_text(), "# Mine\n")
        command = json.loads((claude / "settings.json").read_text())["hooks"]["SessionStart"][0]["hooks"][0]["command"]
        self.assertTrue(command.endswith(" run"))


if __name__ == "__main__":
    unittest.main()

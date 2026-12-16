"""Tests for claude-as in .zsh/functions.zsh. They work only in temporary folders, with HOME
there and a fake `claude` that prints what it was given.

    python3 -I -m unittest discover -s scripts/tests
"""

from __future__ import annotations

import json
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

FUNCTIONS = Path(__file__).resolve().parent.parent.parent / ".zsh" / "functions.zsh"
ZSH = shutil.which("zsh")

# Prints its arguments, CLAUDE_CONFIG_DIR and the auth variables as JSON, then exits with
# $FAKE_EXIT so the tests can see the status come back.
FAKE_CLAUDE = """#!/usr/bin/env python3
import json, os, sys
keys = ("CLAUDE_CONFIG_DIR", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "KEEP_ME")
print(json.dumps({"args": sys.argv[1:], "env": {k: os.environ.get(k) for k in keys}}))
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
"""


@unittest.skipUnless(ZSH, "zsh is not installed")
class ClaudeAsTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home = self.tmp / "home"
        (self.home / ".claude").mkdir(parents=True)
        (self.home / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
        (self.home / ".claude.json").write_text("{}", encoding="utf-8")
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        claude = bin_dir / "claude"
        claude.write_text(FAKE_CLAUDE, encoding="utf-8")
        claude.chmod(0o755)
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "ANTHROPIC_API_KEY": "key-from-shell",
            "ANTHROPIC_AUTH_TOKEN": "token-from-shell",
            "CLAUDE_CODE_OAUTH_TOKEN": "oauth-from-shell",
            "CLAUDE_CONFIG_DIR": "/somewhere/else",
            "KEEP_ME": "kept",
        }
        self.root = self.home / ".claude-profiles"

    def run_zsh(self, script: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [ZSH, "-f", "-c", f'source "$1"; {script}', "zsh", str(FUNCTIONS)],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def claude_as(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [ZSH, "-f", "-c", 'source "$1"; shift; claude-as "$@"', "zsh", str(FUNCTIONS), *args],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def make_private(self, *folders: Path) -> None:
        """Makes the profile's folders the way claude-as would: private to the user."""
        for folder in folders:
            folder.mkdir(parents=True, exist_ok=True)
            while True:  # the folder and each one above it, up to the profiles folder
                folder.chmod(0o700)
                if folder == self.root:
                    break
                folder = folder.parent

    def test_runs_claude_with_the_profile_folder(self) -> None:
        result = self.claude_as("work", "-p", "hi")
        self.assertEqual(result.returncode, 0, result.stderr)
        out = json.loads(result.stdout)
        self.assertEqual(out["env"]["CLAUDE_CONFIG_DIR"], str(self.root / "work" / "cli"))
        self.assertEqual(out["args"], ["-p", "hi"])

    def test_arguments_pass_through_unchanged(self) -> None:
        args = ["--model", "x", "two words", "", "--", "*", "$HOME", "-p"]
        out = json.loads(self.claude_as("work", *args).stdout)
        self.assertEqual(out["args"], args)

    def test_no_arguments_after_the_name(self) -> None:
        out = json.loads(self.claude_as("work").stdout)
        self.assertEqual(out["args"], [])

    def test_auth_variables_are_left_out_and_others_kept(self) -> None:
        env = json.loads(self.claude_as("work").stdout)["env"]
        self.assertIsNone(env["ANTHROPIC_API_KEY"])
        self.assertIsNone(env["ANTHROPIC_AUTH_TOKEN"])
        self.assertIsNone(env["CLAUDE_CODE_OAUTH_TOKEN"])
        self.assertEqual(env["KEEP_ME"], "kept")

    def test_exit_status_comes_back(self) -> None:
        self.assertEqual(self.claude_as("work", FAKE_EXIT="7").returncode, 7)

    def test_profile_is_private_and_empty(self) -> None:
        self.claude_as("work")
        for folder in (self.root, self.root / "work", self.root / "work" / "cli"):
            self.assertTrue(folder.is_dir())
            self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700, folder)
        self.assertEqual(list((self.root / "work" / "cli").iterdir()), [])

    def test_main_setup_is_not_touched(self) -> None:
        before = sorted(p.name for p in (self.home / ".claude").iterdir())
        self.claude_as("work")
        self.assertEqual(sorted(p.name for p in (self.home / ".claude").iterdir()), before)
        self.assertEqual((self.home / ".claude.json").read_text(encoding="utf-8"), "{}")

    def test_claude_as_home_moves_the_profiles(self) -> None:
        other = self.tmp / "elsewhere"
        out = json.loads(self.claude_as("work", CLAUDE_AS_HOME=str(other)).stdout)
        self.assertEqual(out["env"]["CLAUDE_CONFIG_DIR"], str(other / "work" / "cli"))
        self.assertFalse(self.root.exists())

    def test_bad_names_are_refused(self) -> None:
        for name in ("", "default", "Work", "../x", "a/b", "-p", "_x", "a b", "x" * 33, "wörk"):
            with self.subTest(name=name):
                result = self.claude_as(name)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
        self.assertFalse(self.root.exists())

    def test_longest_name_is_accepted(self) -> None:
        self.assertEqual(self.claude_as("a" * 32).returncode, 0)

    def test_no_name_lists_profiles(self) -> None:
        self.claude_as("work")
        self.claude_as("personal")
        result = self.claude_as()
        self.assertEqual(result.returncode, 2)
        self.assertIn("personal, work", result.stderr)

    def test_linked_profile_folder_is_refused(self) -> None:
        self.make_private(self.root / "work")
        (self.root / "work" / "cli").symlink_to(self.home / ".claude")
        result = self.claude_as("work")
        self.assertEqual(result.returncode, 1)
        self.assertIn("is a link", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_linked_root_is_refused(self) -> None:
        self.root.symlink_to(self.home / ".claude")
        self.assertEqual(self.claude_as("work").returncode, 1)

    def test_link_into_main_setup_is_refused(self) -> None:
        cli = self.root / "work" / "cli"
        self.make_private(cli)
        (cli / "settings.json").symlink_to(self.home / ".claude" / "settings.json")
        result = self.claude_as("work")
        self.assertEqual(result.returncode, 1)
        self.assertIn("links to your main setup", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_existing_folder_others_can_open_is_refused(self) -> None:
        for folder in ("root", "profile", "cli"):
            with self.subTest(folder=folder):
                self.claude_as("work")
                target = {"root": self.root, "profile": self.root / "work", "cli": self.root / "work" / "cli"}[folder]
                target.chmod(0o755)
                result = self.claude_as("work")
                self.assertEqual(result.returncode, 1)
                self.assertIn("chmod 700", result.stderr)
                self.assertEqual(result.stdout, "")
                target.chmod(0o700)
                self.assertEqual(self.claude_as("work").returncode, 0)

    def test_existing_private_folders_are_accepted(self) -> None:
        self.make_private(self.root / "work" / "cli")
        self.assertEqual(self.claude_as("work").returncode, 0)

    def nested(self) -> Path:
        cli = self.root / "work" / "cli"
        self.make_private(cli)
        (cli / "plugins" / "deep").mkdir(parents=True)
        return cli

    def test_nested_link_into_main_setup_is_refused(self) -> None:
        (self.home / ".claude" / "plugins").mkdir()
        cli = self.nested()
        (cli / "plugins" / "deep" / "shared").symlink_to(self.home / ".claude" / "plugins")
        result = self.claude_as("work")
        self.assertEqual(result.returncode, 1)
        self.assertIn("links to your main setup", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_nested_link_to_main_json_is_refused(self) -> None:
        cli = self.nested()
        (cli / "plugins" / "state.json").symlink_to(self.home / ".claude.json")
        self.assertEqual(self.claude_as("work").returncode, 1)

    def test_link_to_a_folder_above_main_setup_is_refused(self) -> None:
        cli = self.nested()
        (cli / "plugins" / "home").symlink_to(self.home)
        result = self.claude_as("work")
        self.assertEqual(result.returncode, 1)
        self.assertIn("links to your main setup", result.stderr)

    def test_relative_nested_link_into_main_setup_is_refused(self) -> None:
        cli = self.nested()
        up = "../" * len((cli / "plugins" / "deep").relative_to(self.home).parts)
        (cli / "plugins" / "deep" / "rel").symlink_to(up + ".claude/settings.json")
        self.assertEqual(self.claude_as("work").returncode, 1)

    def link_main_setup(self) -> Path:
        """Turns ~/.claude and ~/.claude.json into links to a folder elsewhere, as a dotfiles setup might."""
        real = self.tmp / "real-setup"
        real.mkdir()
        (self.home / ".claude").rename(real / "claude")
        (self.home / ".claude.json").rename(real / "claude.json")
        (real / "claude" / "plugins").mkdir()
        (self.home / ".claude").symlink_to(real / "claude")
        (self.home / ".claude.json").symlink_to(real / "claude.json")
        return real

    def test_link_into_linked_main_setup_is_refused(self) -> None:
        real = self.link_main_setup()
        cli = self.nested()
        (cli / "plugins" / "shared").symlink_to(real / "claude" / "plugins")
        result = self.claude_as("work")
        self.assertEqual(result.returncode, 1)
        self.assertIn("links to your main setup", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_link_to_linked_main_json_is_refused(self) -> None:
        real = self.link_main_setup()
        cli = self.nested()
        (cli / "state.json").symlink_to(real / "claude.json")
        self.assertEqual(self.claude_as("work").returncode, 1)

    def test_link_to_folder_above_linked_main_setup_is_refused(self) -> None:
        real = self.link_main_setup()
        cli = self.nested()
        (cli / "plugins" / "up").symlink_to(real)
        self.assertEqual(self.claude_as("work").returncode, 1)

    def test_link_through_main_setup_link_is_refused(self) -> None:
        self.link_main_setup()
        cli = self.nested()
        (cli / "plugins" / "via").symlink_to(self.home / ".claude" / "plugins")
        self.assertEqual(self.claude_as("work").returncode, 1)

    def test_linked_main_setup_alone_is_fine(self) -> None:
        self.link_main_setup()
        self.assertEqual(self.claude_as("work").returncode, 0)

    def test_link_loop_does_not_hang(self) -> None:
        cli = self.nested()
        (cli / "plugins" / "deep" / "loop").symlink_to(cli / "plugins")
        (cli / "plugins" / "self").symlink_to("self")
        result = subprocess.run(
            [ZSH, "-f", "-c", 'source "$1"; shift; claude-as "$@"', "zsh", str(FUNCTIONS), "work"],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_link_elsewhere_is_allowed(self) -> None:
        cli = self.root / "work" / "cli"
        self.make_private(cli)
        (self.tmp / "repo-skills").mkdir()
        (cli / "skills").symlink_to(self.tmp / "repo-skills")
        self.assertEqual(self.claude_as("work").returncode, 0)

    def test_missing_claude(self) -> None:
        result = self.claude_as("work", PATH="/usr/bin:/bin")
        self.assertEqual(result.returncode, 127)
        self.assertIn("isn't installed", result.stderr)

    def test_plain_claude_is_unchanged(self) -> None:
        result = self.run_zsh("whence -w claude")
        self.assertEqual(result.stdout.strip(), "claude: command")
        out = json.loads(self.run_zsh("claude -p hi").stdout)
        self.assertEqual(out["env"]["CLAUDE_CONFIG_DIR"], "/somewhere/else")


if __name__ == "__main__":
    unittest.main()

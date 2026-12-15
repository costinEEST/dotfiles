# Set up a machine

```sh
git clone git@github.com:costinEEST/dotfiles.git ~/Desktop/github/dotfiles
~/Desktop/github/dotfiles/install.sh --dry-run   # what it would do
~/Desktop/github/dotfiles/install.sh             # link the shell files
~/Desktop/github/dotfiles/install.sh --brew      # also Homebrew and the Brewfile
~/Desktop/github/dotfiles/install.sh --apps      # also the apps in Brewfile.apps (macOS)
```

[`install.sh`](install.sh) links `.zshenv`, `.zprofile`, `.zshrc` and `.zsh/*.zsh` into your home folder, so editing
them here changes your shell. Run it again whenever you like: links already in place are left alone. A file that is
already in your home folder and differs from the repo's is renamed to `<name>.bak-<date>`, never overwritten.
`--brew` installs Homebrew if it is missing, then the command-line tools in [`Brewfile`](Brewfile); `--apps` also
installs the apps in [`Brewfile.apps`](Brewfile.apps). Both lists are what this Mac has now: trim them for a new one.
It needs only the bash that comes with macOS. Linking also works on Linux; `--brew` is meant for macOS and untested on Linux
(the Brewfile's Java cask is skipped elsewhere, and `--apps` is macOS only).

Lines that belong to one machine go in `~/.zshrc.local`, which `.zshrc` loads and the repo doesn't hold. Installers
(nvm, acme.sh, Kiro) append to `~/.zshrc`, which is a link into the repo, so their lines show up in `git status`: move
them to `~/.zshrc.local`.

# Scripts

| File | What it is |
|---|---|
| [`scripts/convert-skill.py`](scripts/convert-skill.py) | Makes the skills and rules of one coding agent (Codex, Claude Code, Kiro, Cursor, Copilot, ...) available to Codex, Claude Code or Kiro. Python 3.9+, no dependencies. **Documentation: [`scripts/convert-skill.md`](scripts/convert-skill.md).** |
| [`skills/`](skills/README.md) | Skills kept here and installed for every agent with `convert-skill.py --global`: [`document-reader`](skills/document-reader/SKILL.md) reads long PDFs, e-books, Word, PowerPoint and LaTeX files a part at a time. Also: [how to write a skill: Jev to design, Osmani to audit](skills/README.md#writing-a-skill-jev-to-design-osmani-to-audit), and [what Codex taught us](skills/README.md#what-codex-taught-us-about-skills-written-in-claude-code). |
| [`scripts/sync-skills-rule.md`](scripts/sync-skills-rule.md) | A user-level rule that makes Codex, Claude Code and Kiro run `convert-skill.py --sync` once per session, so a project's skills work in whichever agent opens it. See [Make agents convert skills on their own](scripts/convert-skill.md#make-agents-convert-skills-on-their-own). |

Quick start, from a project root:

```sh
bash -o pipefail -c 'curl -fsSL https://raw.githubusercontent.com/costinEEST/dotfiles/main/scripts/convert-skill.py | python3 - --sync --target kiro'
```

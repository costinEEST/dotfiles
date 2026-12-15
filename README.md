# TODO 

- https://github.com/rajrawat37/dotfiles/blob/main/bootstrap.sh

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

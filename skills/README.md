# Skills

| Skill                                                         | What it does                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| ------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| [`document-reader`](document-reader/SKILL.md)                 | Reads long documents a part at a time: PDF (scans too, with OCR), EPUB, MOBI/AZW3, Word (.docx, .doc), PowerPoint (.pptx) and LaTeX. Downloads or takes a file, indexes one text file per page, slide or part, searches, shows text with the numbers to cite, renders a page or slide as an image, saves the pictures, keeps it for later questions. Script: [`document-reader/scripts/docread.py`](document-reader/scripts/docread.py), one reader per format in [`readers/`](document-reader/scripts/readers/). Was `pdf-reader`.                                                                                                                                                                                                                                                                                                                                                  |
| [`leftover-cleaner`](leftover-cleaner/SKILL.md)               | Finds development leftovers (node_modules, virtual environments, build folders, package caches, Xcode data, Docker/Podman/nerdctl images, containers and volumes, Ollama models, `.document-reader/` and other per-project tool folders) and removes the ones you choose on an accessible local page: to the Trash by default, with the tools' own commands for containers, models and indexed caches. Scanner: Python's `os.scandir` in threads, no install. Script: [`leftover-cleaner/scripts/leftovers.py`](leftover-cleaner/scripts/leftovers.py). When leftovers don't explain a full disk, [`disk_usage.py`](leftover-cleaner/scripts/disk_usage.py) shows what does. Tested on macOS. An earlier version was tested on Linux (in a container), but not the changes since December 26, 2026. Not yet run on Windows: [how to test it there](leftover-cleaner/SKILL.md#rules). |
| [`offline-website`](offline-website/SKILL.md)                 | Makes a website work without internet. Default: a button that saves the site, with a progress bar, cancel, updates and clear error messages ([example](offline-website/examples/button/)). Small sites can save themselves ([example](offline-website/examples/automatic/)). Optionally installable. Also has seven service worker traps with bad and good code, [`build-offline-list.mjs`](offline-website/scripts/build-offline-list.mjs), which lists the files to save, and [`offline-check.mjs`](offline-website/scripts/offline-check.mjs), which tests with the connection really cut (Node.js 22+, Chrome). Tested on macOS with Chrome.                                                                                                                                                                                                                                     |
| [`troubleshoot-chrome-mcp`](troubleshoot-chrome-mcp/SKILL.md) | Recovers Chrome DevTools MCP from a locked browser profile, stale Chrome or Edge processes, script-path restrictions and local-server startup failures. Includes safe process inspection and retry commands.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |

- [Skills](#skills)
  - [Install a skill for every agent](#install-a-skill-for-every-agent)
  - [Writing a skill: Jev to design, Osmani to audit](#writing-a-skill-jev-to-design-osmani-to-audit)
  - [What Codex taught us about skills written in Claude Code](#what-codex-taught-us-about-skills-written-in-claude-code)

## Install a skill for every agent

The folders here are the originals. `./install.sh --skills`, from the root of the repository, installs all of them at
user level, so they work in every project: Codex and Claude Code get a symlink to this folder, Kiro a copy (it ignores
symlinked skills). After a change to a skill, Codex and Claude Code see it at once through the link; run the command
again to refresh Kiro's copy. See [Update](../README.md#update).

| Local agent | User-level folder                                     |
| ----------- | ----------------------------------------------------- |
| Codex       | `~/.agents/skills/`                                   |
| Claude Code | `~/.claude/skills/` (or `$CLAUDE_CONFIG_DIR/skills/`) |
| Kiro        | `~/.kiro/skills/`                                     |

These locations make each skill available across local projects. Agents select the skill when its name or description
matches a task. Open a new session if a newly installed skill does not appear, or invoke it by name when troubleshooting.
Kiro custom agents may require adding the global skill to their resources. Cloud sessions have separate skill settings.

To install a single skill from the dotfiles root on macOS/Linux:

```sh
for agent in codex claude kiro; do
  python3 scripts/convert-skill.py --global --target "$agent" skills/troubleshoot-chrome-mcp
done
```

On Windows, run from the cloned dotfiles root in PowerShell, with Python 3.9+:

```powershell
foreach ($agent in 'codex', 'claude', 'kiro') {
  py -3 scripts/convert-skill.py --global --target $agent skills/troubleshoot-chrome-mcp
  if ($LASTEXITCODE -ne 0) { throw "Skill installation failed for $agent" }
}
```

The converter can fall back to ordinary copies when symlinks are unavailable. To refresh a previously installed copy,
repeat the targeted conversion with `--force` after confirming it contains no local edits. On macOS/Linux,
`./install.sh --skills` also refreshes this repository's Kiro copies. The MCP connection itself is configured separately
at user scope using the instructions in [troubleshoot-chrome-mcp](troubleshoot-chrome-mcp/SKILL.md).

User-level skill locations: [Codex](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills),
[Claude Code](https://code.claude.com/docs/en/skills#choose-where-skills-load),
[Kiro](https://kiro.dev/docs/cli/skills/).

`document-reader` keeps its documents and their text in `.document-reader/` at the project root (or
`$DOCUMENT_READER_HOME`): the one place an agent's sandbox can always write, such as Codex's. The folder ignores itself
in Git (its `.gitignore` holds `*`), and stays: documents are kept for later questions until you ask to remove one.
Each project indexes its own copy. If the project is in a synced folder (iCloud Desktop, Dropbox), the text is synced
with it. A `.pdf-reader/` library from before the rename is moved there on the first run.

EPUB, Word, PowerPoint and LaTeX need only Python. PDF and MOBI/AZW3 need `uv` (or
`python3 -m pip install pypdf mobi`). Rendering pages needs poppler's `pdftoppm` (macOS: `brew install poppler`), and
rendering slides LibreOffice too. Scanned PDF pages without a text layer are read with macOS's built-in text
recognition on a Mac (uv fetches `pyobjc-framework-Vision`), and with Tesseract elsewhere (`apt install
tesseract-ocr`). An old `.doc` is converted with macOS's `textutil`, else LibreOffice or antiword.

## Writing a skill: Jev to design, Osmani to audit

1. **Design with the Jev paper** ([*Jev Engineering for Coding
   Agents*](https://jevforagents.com/media/Jev-Engineering-for-Coding-Agents.pdf), September 2026), while you write. It
   is a note on designing an agent, not a guide to skills, but three of its points decide what goes where. Text loaded
   in every session is paid for on every turn (system prompt, tool schemas and `AGENTS.md`: 5–12% of tokens, its
   estimate for a typical CLI session), so keep always-on rules short. Show a cheap map first and the detail only when
   it is chosen (its "tiered disclosure"): a short `SKILL.md`, detail in files it names. Attach instructions to the
   condition that needs them (its "conditional instructions", such as a footguns file per folder), not to the whole
   session. It also finds that reading, searching and command output take most of a session's tokens; hence our rule,
   not the paper's, that a skill's scripts print only the slice a question needs (one page of a PDF, one section).
2. **Audit with Addy Osmani's [*Audit Your Agent Files*](https://www.oreilly.com/radar/audit-your-agent-files/)**
   (O'Reilly Radar, 2026-12-11), once the draft works, and again when the agents or models change. Delete what the agent
   does anyway; keep what it can't infer (the right checks, expensive or dangerous commands, what must stay untouched,
   unusual conventions); one home per fact; and turn every rule that must always hold into a hook, a permission or a
   test instead of prose. Check that each description starts with when to use the skill, the trigger first, since the
   description is all an agent sees before it loads the skill. Then the **removal test**: ask three or four typical
   questions with and without the skill and compare the answers. A skill that changes nothing goes.
3. **Convert with `convert-skill.py`**, which prints [portability warnings](../scripts/convert-skill.md#portability-warnings)
   for what each target agent won't understand. Fix the original, convert again.

Design before the audit, because the audit needs something to cut against.

**Not used: [NVIDIA SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator).** Tried on the Hacktor Watch mentor
skill (2026-12-14). For skills kept for your own agents, it adds little to the steps above:

- Its `harness-check` (will each agent load the skill?) is where step 3's warnings come from: they implement its
  Codex and Claude Code rules. What is left are agents not used here (Copilot, OpenCode, Hermes, ...). It also
  follows a symlinked skill folder to its real path, so a skill in `.claude/skills` linked from `.agents/skills`
  showed "Codex: not loaded" although Codex loads it through the link.
- Its `quality-check` score (76/100 for the mentor skill) rewards adding `## Purpose`, `## Limitations` and
  `## Troubleshooting` sections, a `run_script()` example and `metadata.author`/`tags`: the kind of text step 2 deletes.
- Its Tier 3, an agent run with and without the skill, measures what the removal test checks by hand, but needs an
  NVIDIA API key, Docker and a set of test tasks.

It is the right tool for skills other people install, from a shared or public repository, checked in CI on every
change: there the load check across many agents and the secret, license and script scans pay off.

## What Codex taught us about skills written in Claude Code

From running the Hacktor Watch mentor skill, written in Claude Code, in Codex (December 2026):

| What happened                                                                                                                        | Rule                                                                                                  | Checked by                                                         |
| ------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| The skill said to open a PDF page "with the Read tool" and `pages:`; Codex has neither                                               | Name the action ("render the page with `pdftoppm`, open the PNG"), not one agent's tool               | `convert-skill.py` warning                                         |
| A command used `backup/...` from the project root, while the skill said to run it from the skill folder: "No such file or directory" | Say which folder commands run from, and write every path from there. Agents start in the project root | `convert-skill.py` warning (when the skill names the skill folder) |
| Allow/ask/deny rules lived in `.claude/settings.json`, which Codex doesn't read                                                      | Keep a one-paragraph version of the rules in the skill or `AGENTS.md` for other agents                | by hand                                                            |
| Repo rules lived in the skill, which loads only for its topic                                                                        | Repo rules go in `AGENTS.md`; `CLAUDE.md` contains `@AGENTS.md`                                       | by hand                                                            |
| `.agents/skills/<name>` is a link to `.claude/skills/<name>`, plus Codex's `agents/openai.yaml`                                      | Commit the original only; the link and `openai.yaml` are listed in `.git/info/exclude`                | `convert-skill.py`                                                 |

SkillEvaluator's harness profiles add what we didn't hit ourselves: `${CLAUDE_SKILL_DIR}`, `$ARGUMENTS`,
`when_to_use` and `allowed-tools` are Claude Code only; Codex drops a skill whose `SKILL.md` starts with a BOM or has
tabs or duplicate keys in its front matter, and keeps only the start and end of a `SKILL.md` over about 40 KB.
`convert-skill.py` warns about all of them.

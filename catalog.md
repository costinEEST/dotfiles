# Catalog

External skills, MCP servers, tools and agent harnesses, and when each is worth using. The skills written here are in
[`skills/`](skills/README.md); what `install.sh` installs is in [`Brewfile`](Brewfile) and
[`Brewfile.apps`](Brewfile.apps).

- [Skills](#skills)
- [MCP servers](#mcp-servers)
- [Tools](#tools)
- [Agent harnesses](#agent-harnesses)
- [Adding an entry](#adding-an-entry)

## Skills

### [modern-web-guidance](https://github.com/GoogleChrome/modern-web-guidance)

Searchable guides to current web platform features, so that agents don't fall back on older patterns.

- **Use when:** writing or reviewing HTML, CSS or client-side JavaScript, or looking for legacy patterns to modernize.
- **Status:** Using
- **Works with:** Codex, Claude Code. Kiro needs a real copy of the skill folder, because it ignores linked skills.
- **Limitations:** needs Node.js 22 or later. Nothing on backend code or build tools.

## MCP servers

None yet.

## Tools

### [NVIDIA SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator)

Checks agent skills for quality, security and compatibility, and compares an agent's results with and without a skill.

- **Use when:** publishing skills that other people install, with checks in CI on every change.
- **Status:** Rejected for personal skills
- **Why:** it adds little to the checks already used here. See the [evaluation](skills/README.md#writing-a-skill-jev-to-design-osmani-to-audit).
- **Last reviewed:** 2026-12-14

## Agent harnesses

None yet.

## Adding an entry

Put a project under the one category that fits it best, and mention its other uses in the description. Add a category
when none fits. Rejected projects stay in their category, so the reason is there when the question comes up again.

```markdown
### [name](https://github.com/owner/repo)

What it is, in one sentence.

- **Use when:** the task or problem that should bring it to mind.
- **Status:** one of the values below
```

| Status | Meaning |
|---|---|
| Using | Part of the current setup. |
| Recommended | Tried and good, but not in use now. |
| Evaluating | On trial. |
| To explore | Looks promising, not tried. |
| Rejected | Tried or studied, and not worth using. Say for what, if it depends. |

Add these only when they say something:

- **Works with:** which of Codex, Claude Code and Kiro, when it isn't all of them.
- **Limitations:** what would change the decision to use it.
- **Why:** the reason for the status. Always give one for a rejected project.
- **Instead of:** the alternatives, and why this one wins, when several entries solve the same problem.
- **Last reviewed:** `YYYY-MM-DD`, the last time you really evaluated it, not the last edit.

Link to the project's own install instructions and to longer notes in this repository instead of copying them.

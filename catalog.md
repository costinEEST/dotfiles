# Catalog

External skills, MCP servers, tools, agents and harnesses, and when each is worth using. The skills written here are in
[`skills/`](skills/README.md); what `install.sh` installs is in [`Brewfile`](Brewfile) and
[`Brewfile.apps`](Brewfile.apps).

- [Skills](#skills)
- [MCP servers](#mcp-servers)
- [Tools](#tools)
- [Agents and harnesses](#agents-and-harnesses)
- [Adding an entry](#adding-an-entry)

## Skills

### [find-skills](https://github.com/vercel-labs/skills/tree/main/skills/find-skills)

Teaches an agent to search [skills.sh](https://skills.sh/) for a skill that fits the task, and to install it with the
`npx skills` command.

- **Use when:** looking for an existing skill, or giving an agent an ability it lacks and will need again. Not as a
  first step in ordinary tasks.
- **Status:** Using
- **Works with:** Codex, Claude Code. Kiro needs a real copy of the skill folder, because it ignores linked skills.
- **Limitations:** it judges a skill by installs, stars and publisher, not by what it says. Read a skill before
  installing it: the install command it suggests has `-y`, which skips the confirmation.

### [modern-web-guidance](https://github.com/GoogleChrome/modern-web-guidance)

Searchable guides to current web platform features, so that agents don't fall back on older patterns.

- **Use when:** writing or reviewing HTML, CSS or client-side JavaScript, or looking for legacy patterns to modernize.
- **Status:** Using
- **Works with:** Codex, Claude Code. Kiro needs a real copy of the skill folder, because it ignores linked skills.
- **Limitations:** needs Node.js 22 or later. Nothing on backend code or build tools.

## MCP servers

### [Chrome DevTools MCP](https://github.com/ChromeDevTools/chrome-devtools-mcp)

Lets an agent drive and inspect its own Chrome or Edge window through DevTools: open and navigate pages, click, run
scripts, read the console and network requests, and record performance traces.

- **Use when:** checking a web page or local site in a real browser, or debugging what it logs, requests or renders.
- **Status:** Using, with Microsoft Edge: Codex and Kiro share the default profile, Claude Code runs `--isolated`.
- **Limitations:** its default browser profile is persistent and holds one browser at a time, so a second client, or a
  leftover browser from an earlier session, fails with "The browser is already running". Give each further client
  `--isolated` or its own `--userDataDir`. That browser has none of your own sign-ins. `chrome-devtools-mcp@latest`
  runs whatever npm has at each start.
- **Install:** the setup and recovery steps for Codex, Claude Code and Kiro are in
  [`troubleshoot-chrome-mcp`](skills/troubleshoot-chrome-mcp/SKILL.md).
- **Last reviewed:** 2026-12-21

## Tools

### [agent-memory](https://github.com/DanielCauser/agent-memory)

Collects lasting lessons from past coding-agent sessions, once a day, into one local vault of Markdown notes. Agents
look notes up with its `pkm` command.

- **Use when:** repeating the same corrections, preferences or environment details to different agents or in different
  projects.
- **Status:** Rejected
- **Why:** set up for Claude Code, then removed before its first run. That run would have sent recent sessions from every
  supported agent it found to one model, unscanned for secrets, with no setting to leave an agent out.
- **Works with:** Claude Code. Codex too, but its author hasn't tested that on a live install. Kiro isn't supported: it
  could look notes up with `pkm`, but its sessions aren't collected.
- **Limitations:** first published in December 2026. A model reads what you and the agent wrote in each session, and
  secrets are filtered only from what it returns, so use a local model or one you trust with that text. The vault also
  keeps raw sessions, so keep it out of this repository. Needs Python 3.11 or later and Git; no Windows.
- **Install:** [setup guide](https://github.com/DanielCauser/agent-memory/blob/main/docs/AGENT-SETUP.md), written for an
  agent to follow.
- **Source:** [the author's announcement](https://www.linkedin.com/posts/daniel-causer-1837a330_i-use-claude-code-every-day-and-i-think-its-share-7538679118620655616-zO_T).
- **Last reviewed:** 2026-12-20

### [NVIDIA SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator)

Checks agent skills for quality, security and compatibility, and compares an agent's results with and without a skill.

- **Use when:** publishing skills that other people install, with checks in CI on every change.
- **Status:** Rejected for personal skills
- **Why:** it adds little to the checks already used here. See the [evaluation](skills/README.md#writing-a-skill-jev-to-design-osmani-to-audit).
- **Last reviewed:** 2026-12-14

### [Rex](https://www.superlogical.com/rex)

A terminal app whose sessions run on a server, so they outlast the window and open from other devices. Its `rex`
command and agent skill let agents open tabs, run commands and read the output.

- **Use when:** running several agents or long jobs side by side, or picking up the same session from another device.
- **Status:** Evaluating
- **Works with:** Codex and Claude Code, through [its own skill](https://www.superlogical.com/rex/docs/automate/agent-skill).
  Its setup doesn't cover Kiro, which can follow the guide that `rex skill show` prints.
- **Limitations:** an agent that can run `rex` can read and type in the other Rex terminals it can reach, not only its
  own. Rex puts `rex` on the `PATH` only in the terminals it opens, so start the agent in one of them.
- **Install:** [Rex's instructions](https://www.superlogical.com/rex/docs/installation). The Mac app needs macOS 15 or
  later.

## Agents and harnesses

Complete agents, and the harnesses that run a model in a loop with tools.

### [android_agent](https://github.com/fetidness/android_agent)

An autonomous agent that runs as an app on an Android phone, without root. It controls the phone through ADB and
Android's own services, and has a Debian system, compilers and local speech recognition on board. By default it
also keeps a memory of lasting facts between sessions and writes its own skills from longer tasks.

- **Use when:** an agent should operate a spare Android phone itself: its apps, settings, sensors and camera.
- **Status:** To explore
- **Works with:** DeepSeek's API only, with your own key. It's separate from Codex, Claude Code and Kiro.
- **Limitations:** can't be installed or built from the repository alone: the 2.4 GB app isn't public, and access is by
  request in a GitHub issue. Setup won't start without access to the camera, microphone, location, contacts, photos,
  notifications and all files, and the app also asks for SMS, calls and calendar. Voice audio stays on the phone, but
  prompts and tool results go to DeepSeek, with only text that looks like a credential masked. Its default safe mode
  refuses the most destructive commands, but runs other risky ones with only a warning. The author advises a dedicated
  phone and no system updates. The repository has no license.
- **Source:** [the author's announcement](https://www.facebook.com/groups/linuxRO/permalink/29823946277235490), in
  Romanian.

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
- **Install:** a link to the project's instructions, when the main link doesn't lead straight to them.
- **Source:** an announcement or article that says more than the project's own page.
- **Last reviewed:** `YYYY-MM-DD`, the last time you really evaluated it, not the last edit.

Link to the project's own install instructions and to longer notes in this repository instead of copying them.

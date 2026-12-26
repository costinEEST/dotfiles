# dotfiles

Shell settings, Homebrew lists, and skills for coding agents (Codex, Claude Code, Kiro), with the script that makes
one agent's skills work in the others.

- [Set up a machine](#set-up-a-machine)
- [Update](#update)
- [Claude Code: the app and the command line update separately](#claude-code-the-app-and-the-command-line-update-separately)
- [Separate Claude Code profiles: `claude-as`](#separate-claude-code-profiles-claude-as)
- [What fills the disk: `disk-usage`](#what-fills-the-disk-disk-usage)
- [Short container commands: `d`](#short-container-commands-d)
- [SessionStart hooks for Claude Code and Codex](#sessionstart-hooks-for-claude-code-and-codex)
- [`install.sh` options](#installsh-options)
- [Settings for one machine only](#settings-for-one-machine-only)
- [Secrets](#secrets)
- [What is in the repository](#what-is-in-the-repository)
- [Skills for coding agents](#skills-for-coding-agents)
- [Checks before a commit](#checks-before-a-commit)

## Set up a machine

Clone the repository anywhere and run `install.sh` from the clone. Every command below runs from the root of the
clone.

```sh
git clone git@github.com:costinEEST/dotfiles.git
cd dotfiles
./install.sh --dry-run    # see what it would do
./install.sh --skills     # link the shell files, install the skills
```

Add `--brew` or `--apps` on a new Mac (see [options](#installsh-options)).

The files in your home folder become links to the clone, so keep the clone where it is. If you move it, run
`./install.sh --skills` again from its new place: the old links are renamed to `<name>.bak-<date>` and new ones are
made, and the skill links and the hooks get the new path (trust Codex's hook again).

## Update

```sh
git pull
./install.sh --skills
```

This one command brings Codex, Claude Code and Kiro up to date with the skills in [`skills/`](skills/README.md), and
installs what converts a project's skills for each agent (see below):

- **Codex and Claude Code** get links to the skill folders in the clone, so `git pull` alone updates them. The command
  is needed only for a new skill.
- **Kiro** ignores linked skills and gets copies, which the command replaces. A skill of yours in `~/.kiro/skills`
  with the same name as one here is replaced too.
- **All three** get the [documents rule](scripts/documents-rule.md) for reading documents and the
  [Python checks rule](scripts/python-checks-rule.md) for linting, formatting and type-checking changed Python files.
  Each rule is installed in `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md` and `~/.kiro/steering`. Edit a rule here and
  run the command again; a block you delete comes back with the next run.
  [`claude-as` profiles](#separate-claude-code-profiles-claude-as) get neither the skills nor the rules: they share
  nothing with `~/.claude`.
- A skill deleted from `skills/` stays installed; remove it from `~/.agents/skills`, `~/.claude/skills` and
  `~/.kiro/skills` yourself.

Skills of a project, in its own `.agents/skills`, `.claude/skills` or `.kiro/skills` folder, are converted when a
session starts. Kiro gets the [sync-skills rule](scripts/sync-skills-rule.md), which tells the agent to run the
conversion. Claude Code and Codex get [a hook](#sessionstart-hooks-for-claude-code-and-codex) that runs it without the
model; Codex keeps the rule too until you remove it. See
[Make agents convert skills on their own](scripts/convert-skill.md#make-agents-convert-skills-on-their-own).

## Claude Code: the app and the command line update separately

```sh
./install.sh --claude     # or: claude update
```

`--claude` updates only the native install, `~/.local/bin/claude`. Claude Code installed with Homebrew updates with
`brew upgrade --cask claude-code` instead, and `--claude` says so and skips it.

This Mac has two copies of Claude Code, and each updates on its own:

|                                                                  | Where it is                                                                                                   | How it updates                                                                                     |
| ---------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| **The Claude app** (Claude Desktop, with its Code tab)           | `/Applications/Claude.app`. Its Code tab runs a copy of Claude Code that the app keeps inside its own folder. | The app updates itself, and that copy with it. **Check for Updates** in the app covers only these. |
| **The `claude` command** you type in a terminal (native install) | `~/.local/bin/claude`, a link to `~/.local/share/claude/versions/<version>`                                   | Only by itself: `claude update`, or on its own when auto-updates are on.                           |

So the app can say *No Update Available* while the `claude` command is months old. Tools that run `claude` from a
terminal, such as `cprof`, use the command, not the app's copy. `claude --version` shows which version you have.

For the native install, auto-updates are off when `~/.claude.json` has `"autoUpdates": false`, or when
`DISABLE_AUTOUPDATER` is set; then only `claude update` updates it. It keeps earlier versions in
`~/.local/share/claude/versions`.

## Separate Claude Code profiles: `claude-as`

`claude-as NAME` runs Claude Code as a profile of its own: its own sign-in, settings, `CLAUDE.md`, skills, hooks,
plugins, history and MCP servers. Plain `claude` stays your main setup in `~/.claude`.

```sh
claude-as work auth login                # sign the profile in (made on first use)
claude-as work auth status --json        # check who it is signed in as
claude-as work                           # start Claude Code as work
claude-as work --resume                  # everything after the name goes to claude unchanged
claude-as                                # list the profiles
```

- **Where a profile lives:** `~/.claude-profiles/NAME/cli`, private to you (`700`). `CLAUDE_AS_HOME` moves the
  parent folder. Names are `a-z`, `0-9`, `-` and `_`, at most 32 characters; `default` is refused. A folder made
  earlier that others can open is refused, with the `chmod 700` that fixes it.
- **Nothing is shared.** A new profile is empty: nothing is linked to or copied from `~/.claude`. `claude-as`
  refuses a profile folder that is a link, and a profile with a link anywhere inside it into `~/.claude`, to
  `~/.claude.json`, or to a folder above them such as your home folder; when `~/.claude` is itself a link, where it
  leads counts too. It doesn't look inside linked folders.
  To start a profile with your `CLAUDE.md`, copy it, so a change in one can't reach the other:
  `cp ~/.claude/CLAUDE.md ~/.claude-profiles/work/cli/`.
- **Sign-in:** Claude Code keeps each folder's sign-in apart in the Keychain. `ANTHROPIC_API_KEY`,
  `ANTHROPIC_AUTH_TOKEN` and `CLAUDE_CODE_OAUTH_TOKEN` are left out of the command, since any of them would replace
  the profile's sign-in. `auth` needs a recent Claude Code: see [above](#claude-code-the-app-and-the-command-line-update-separately).
- **Always name the profile.** Nothing picks one for you from a folder or a variable.
- **Remove a profile:** `claude-as work auth logout`, then check that `claude-as work auth status --json` says
  `"loggedIn": false` before you delete `~/.claude-profiles/work`. A folder deleted while signed in leaves its sign-in
  in the Keychain.
- Claude Desktop is not covered: it keeps one account.

## What fills the disk: `disk-usage`

```sh
disk-usage                 # browse the current folder, biggest first
disk-usage /               # browse the whole disk
disk-usage --list ~        # print the 20 biggest entries and stop (--top N for more)
disk-usage --deleted       # deleted files a running program still keeps on the disk (macOS, Linux)
```

It opens [ncdu](https://dev.yorhel.nl/ncdu), or [gdu](https://github.com/dundee/gdu) when ncdu isn't installed: arrows
move, `d` deletes, `q` quits. **`d` deletes for good, not to the Trash.** Without either it prints the list. Install one
with `brew install ncdu` (in the [`Brewfile`](Brewfile)), `apt install ncdu`, `dnf install ncdu`, or on Windows, where
ncdu doesn't run natively, `winget install dundee.gdu`.

- It stays on one disk. On macOS, `/` means `/System/Volumes/Data`: from `/` itself every file would count twice.
- Clones (APFS, Btrfs) share their data but count in full, here and in ncdu, so a total can exceed the disk.
- `sudo` doesn't know shell functions. For folders you can't read, run `sudo ncdu -x FOLDER`.
- **Tested only on macOS, with ncdu.** Not yet run on Linux or Windows, in PowerShell, or with gdu.

zsh gets it from [`.zsh/functions.zsh`](.zsh/functions.zsh). It needs Python 3.9+. For other shells, add one of these
with the path of your clone:

```sh
# bash: ~/.bashrc
disk-usage() { python3 -I ~/dotfiles/skills/leftover-cleaner/scripts/disk_usage.py "$@"; }
```

```powershell
# PowerShell, on Windows: the file that $PROFILE names
function disk-usage { py -3 -I "$HOME\dotfiles\skills\leftover-cleaner\scripts\disk_usage.py" @args }
```

## Short container commands: `d`

`d` runs the `do.sh` of the project you are in, so every project answers to the same words:

```sh
d up              # start the containers in the background
d logs web        # follow the logs of one service
d sh              # open a shell in the app's container
d test login      # run the tests that match "login"
d down            # stop
d reset           # delete the containers and volumes, then rebuild; asks first
```

Copy [`templates/do.sh`](templates/do.sh) into the root of a project that has a compose file, then set the service name
and test command at its top. Commit it with the project: people without `d` run `./do.sh up`.

```sh
cp ~/dotfiles/templates/do.sh .    # with the path of your clone
```

- **Podman or Docker:** it uses Podman when it is installed, else Docker. `ENGINE=docker d up` picks one.
- **Podman on a Mac** needs a Linux machine: `podman machine init` once, then `podman machine start` after a restart.
  `podman compose` also needs `docker-compose` or `podman-compose`; Podman Desktop can install the first.
- **`reset` deletes the project's databases** when they are in volumes. Only `y` or `Y` typed at a terminal goes
  ahead: a script, a CI job or a piped `y` is refused.
- For bash, add `d() { ./do.sh "$@"; }` to `~/.bashrc`. There is no Windows version.

## SessionStart hooks for Claude Code and Codex

`./install.sh --skills` adds a `SessionStart` hook that runs
[`scripts/sync-skills-hook.py`](scripts/sync-skills-hook.py) from the clone. When a session starts in a project that has
another agent's skills, the hook makes them available to the agent, using the clone's `convert-skill.py`, so nothing is
downloaded. Claude Code runs it without asking. Codex runs a new or changed hook only after you trust it (see below),
and from then on without asking. The hook works from the project's Git root, so a session opened in a sub-folder finds
the skills too. It is silent unless it added or refreshed a skill, or failed; then you see the lines, and the model gets
them too. A skill added this way may load only in the next session.

**Claude Code**, in `~/.claude` (or `$CLAUDE_CONFIG_DIR`):

- **`settings.json`** gets the hook. Your other settings are kept; a second run reports `ok`.
- **`CLAUDE.md`** loses the sync-skills rule's block, which the hook replaces. When the block was all the file held,
  the file is deleted.
- **Check it:** `/hooks`, in Claude Code in a terminal, lists it.
- **Turn it off:** delete the `SessionStart` entry whose command names `sync-skills-hook.py` from `settings.json`.
  `./install.sh --skills` adds it back.

**Codex**, in `~/.codex` (or `$CODEX_HOME`):

- **`hooks.json`** gets the hook. Codex runs it only once you trust it: `/hooks` in Codex, or **Settings > Hooks** in
  the app. A changed hook needs trusting again, for example after you move the clone.
- **`AGENTS.md`** keeps the sync-skills rule's block, so skills are still converted before you trust the hook. Once a
  fresh session shows the hook converting skills, delete the block (from `<!-- BEGIN converted-rule:
  sync-skills-rule` to its `END` line). Later runs of `./install.sh --skills` leave it out.
- **Turn it off:** delete the `SessionStart` entry whose command names `sync-skills-hook.py` from `hooks.json`. The
  next `./install.sh --skills` adds the hook and the rule back.

Kiro keeps the rule: the Kiro IDE has no user-level hooks.

How the hook differs from the rule, in detail:
[Claude Code and Codex: a hook instead of the rule](scripts/convert-skill.md#claude-code-and-codex-a-hook-instead-of-the-rule).

## `install.sh` options

| Command        | What it does                                                                                                                                                                                                                                                                           |
| -------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `./install.sh` | Links `.zshenv`, `.zprofile`, `.zshrc` and `.zsh/*.zsh` into your home folder.                                                                                                                                                                                                         |
| `--dry-run`    | Says what it would do and changes nothing. Combines with the others.                                                                                                                                                                                                                   |
| `--brew`       | Also installs Homebrew if it is missing, then the command-line tools in [`Brewfile`](Brewfile).                                                                                                                                                                                        |
| `--apps`       | Also the apps in [`Brewfile.apps`](Brewfile.apps). macOS only; implies `--brew`.                                                                                                                                                                                                       |
| `--skills`     | Also installs or updates the skills for Codex, Claude Code and Kiro, the documents and Python checks rules for all three, the sync-skills rule for Codex and Kiro, and its `SessionStart` hook for Claude Code and Codex (see [Update](#update)). Needs Python 3.9+.                   |
| `--claude`     | Also updates the native install of the command-line Claude Code, `~/.local/bin/claude`, with `claude update`; a Homebrew install is skipped, with the `brew upgrade` to use (see [above](#claude-code-the-app-and-the-command-line-update-separately)). The Claude app updates itself. |
| `--help`       | Lists the options.                                                                                                                                                                                                                                                                     |

Running it again is safe: links already in place are left alone. A file in your home folder that differs from the
repo's is renamed to `<name>.bak-<date>`, never overwritten. It needs only the bash that comes with macOS.

Both Brewfiles list what this Mac has now: trim them for a new one. Linking works on Linux too; `--brew` is meant for
macOS and untested on Linux (the Java cask is skipped there).

## Settings for one machine only

Lines that belong to one machine go in `~/.zshrc.local`, which `.zshrc` loads and the repository doesn't hold.

Installers such as nvm, acme.sh and Kiro append to `~/.zshrc`. That file is a link into the repository, so their lines
show up in `git status`: move them to `~/.zshrc.local`.

## Secrets

Don't `export` API keys or tokens in `~/.zshrc.local` or anywhere else. Every process the shell starts can read
exported variables, including a malicious package's install script
([why](https://hugovk.dev/blog/2025/secrets-in-env-vars/)). On macOS, [`.zsh/secrets.zsh`](.zsh/secrets.zsh) keeps
them in the login Keychain and gives each one only to the command that needs it:

```sh
secret-add OPENAI_API_KEY                     # prompts for the value, twice
pbpaste | secret-add OPENAI_API_KEY           # or takes it from a pipe
with-secrets OPENAI_API_KEY -- llm "hello"    # set for this command only
with-secrets AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY -- aws s3 ls
secret-list                                   # names only, never values
secret-rm OPENAI_API_KEY
```

- **A secret `secret-add` creates makes macOS ask you each time it is read.** Click **Allow**, not **Always
  Allow**: Always Allow lets the `security` command read it without asking from then on, and any program running as
  you can run `security`.
- `secret-add --no-confirm NAME` creates a secret that is read without asking. It is weaker: a program running as
  you can read it if it knows the name, and `secret-list` shows the names. Only a program that reads its own
  environment misses it.
- `secret-add` on an existing name changes the value in place. It refuses an empty value, a value of more than one
  line and one over about 3,900 bytes, and then keeps the old one. It keeps the item's access setting too. **`secret-list` marks each secret that is read
  without asking**, whether from `--no-confirm` or an Always Allow click. To make one ask again, `secret-rm` it and
  `secret-add` it.
- **The command's child processes get the secret too.** A command that runs other people's code, such as
  `npm install` or `npm publish` with lifecycle scripts, hands the secret to that code. When a tool can keep its own
  credential, as `gh auth login` and `npm login` do, use that instead.
- A secret you exported before is still in shells that are already open. Open a new terminal after you move it.

## What is in the repository

| Path                                                                 | What it is                                                                                                                                                                                              |
| -------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [`.zshenv`](.zshenv)                                                 | Every shell: Rust's environment, `~/.local/bin` on the `PATH`, telemetry opt-out.                                                                                                                       |
| [`.zprofile`](.zprofile)                                             | Login shells: Homebrew, then [`.zsh/env.zsh`](.zsh/env.zsh) (LLVM, Java 25, labctl, `PATH` order).                                                                                                      |
| [`.zshrc`](.zshrc)                                                   | Interactive shells: the modules in [`.zsh/`](.zsh), then `~/.zshrc.local`.                                                                                                                              |
| [`.zsh/functions.zsh`](.zsh/functions.zsh)                           | `tree`, with a `find` fallback when tree isn't installed; [`claude-as`](#separate-claude-code-profiles-claude-as); [`disk-usage`](#what-fills-the-disk-disk-usage); [`d`](#short-container-commands-d). |
| [`.zsh/secrets.zsh`](.zsh/secrets.zsh)                               | `secret-add`, `with-secrets` and friends: [secrets](#secrets) from the macOS Keychain, never exported.                                                                                                  |
| [`.zsh/completions.zsh`](.zsh/completions.zsh)                       | zsh completion, and labctl's when it is installed.                                                                                                                                                      |
| [`Brewfile`](Brewfile), [`Brewfile.apps`](Brewfile.apps)             | Command-line tools and apps for `--brew` and `--apps`.                                                                                                                                                  |
| [`install.sh`](install.sh)                                           | The installer above.                                                                                                                                                                                    |
| [`templates/do.sh`](templates/do.sh)                                 | Container commands to copy into a project, for [`d`](#short-container-commands-d). Tests in [`scripts/tests/`](scripts/tests/test_do_sh.py).                                                            |
| [`skills/`](skills/README.md)                                        | Skills for every agent: `document-reader`, `leftover-cleaner`, `offline-website` and `troubleshoot-chrome-mcp`.                                                                                         |
| [`catalog.md`](catalog.md)                                           | External skills, MCP servers, tools, agents and harnesses, and when to use each.                                                                                                                        |
| [`scripts/convert-skill.py`](scripts/convert-skill.py)               | Makes one agent's skills and rules available to another. Python 3.9+, no dependencies.                                                                                                                  |
| [`scripts/sync-skills-rule.md`](scripts/sync-skills-rule.md)         | The rule that makes Codex and Kiro run `convert-skill.py --sync` once per session.                                                                                                                      |
| [`scripts/sync-skills-hook.py`](scripts/sync-skills-hook.py)         | The same for Claude Code and Codex, as a `SessionStart` hook. Python 3.9+, no dependencies. Tests in [`scripts/tests/`](scripts/tests/test_sync_skills_hook.py).                                        |
| [`scripts/documents-rule.md`](scripts/documents-rule.md)             | The rule that makes all three agents open documents with `document-reader`.                                                                                                                             |
| [`scripts/python-checks-rule.md`](scripts/python-checks-rule.md)     | The rule that makes all three agents lint, format-check and type-check (with `ty`) the Python files they change.                                                                                        |
| [`scripts/tests/test_claude_as.py`](scripts/tests/test_claude_as.py) | Tests for `claude-as`, with a fake `claude` in a temporary home folder.                                                                                                                                 |
| [`ruff.toml`](ruff.toml)                                             | Lint settings for the Python scripts.                                                                                                                                                                   |

## Skills for coding agents

| Document                                                                             | Read it for                                                                                                                     |
| ------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------- |
| [`skills/README.md`](skills/README.md)                                               | What each skill does and needs, and how to write a skill.                                                                       |
| [`catalog.md`](catalog.md)                                                           | Choosing an external skill, MCP server, tool, agent or harness: what each is for, and what was rejected and why.                |
| [`skills/document-reader/SKILL.md`](skills/document-reader/SKILL.md)                 | Reading long PDFs, e-books, Word, PowerPoint and LaTeX files a part at a time.                                                  |
| [`skills/leftover-cleaner/SKILL.md`](skills/leftover-cleaner/SKILL.md)               | Freeing disk space from `node_modules`, build folders, caches and containers; its commands and tests.                           |
| [`skills/offline-website/SKILL.md`](skills/offline-website/SKILL.md)                 | Making a website work offline, with a save button and progress bar or automatically, and reviewing or testing a service worker. |
| [`skills/troubleshoot-chrome-mcp/SKILL.md`](skills/troubleshoot-chrome-mcp/SKILL.md) | Recovering Chrome DevTools MCP from profile locks, stale browser processes and related connection failures.                     |
| [`scripts/convert-skill.md`](scripts/convert-skill.md)                               | Every option of `convert-skill.py`: converting a project, running it from GitHub without a clone, what to commit.               |
| [`scripts/sync-skills-rule.md`](scripts/sync-skills-rule.md)                         | The command Codex and Kiro run, Windows included.                                                                               |
| [`scripts/sync-skills-hook.py`](scripts/sync-skills-hook.py)                         | What the hook does for Claude Code and Codex; its docstring lists its commands.                                                 |

## Checks before a commit

```sh
uvx ruff check .
uvx ruff format --check .
python3 -I -m unittest discover -s scripts/tests
./install.sh --dry-run --skills
```

`leftover-cleaner` and `offline-website` have their own tests: see "Testing a change to the skill" in
[`leftover-cleaner/SKILL.md`](skills/leftover-cleaner/SKILL.md) and
[`offline-website/SKILL.md`](skills/offline-website/SKILL.md).

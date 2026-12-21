#!/usr/bin/env bash
# Links this repo's shell files into your home folder. Safe to run again.
#
#   ./install.sh             link the files
#   ./install.sh --dry-run   say what it would do, change nothing
#   ./install.sh --brew      also install Homebrew if missing, then the Brewfile
#   ./install.sh --apps      also the apps in Brewfile.apps (macOS; implies --brew)
#   ./install.sh --skills    also install or update this repo's skills for Codex,
#                            Claude Code and Kiro, the documents and Python checks rules
#                            for all three, the sync-skills rule for Codex and Kiro, and
#                            its SessionStart hook for Claude Code and Codex
#   ./install.sh --claude    also update the native install of the command-line Claude Code
#                            (~/.local/bin/claude), which the Claude app's update doesn't cover
#
# A file already in your home folder is never overwritten: if it differs from the
# repo's, it is renamed to <name>.bak-<date> first. Works with macOS's bash 3.2.
set -euo pipefail

dry=0
brew=0
apps=0
skills=0
claude=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) dry=1 ;;
    --brew) brew=1 ;;
    --apps) brew=1 apps=1 ;;
    --skills) skills=1 ;;
    --claude) claude=1 ;;
    -h | --help)
      sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "error: unknown option $arg (try --help)" >&2
      exit 2
      ;;
  esac
done

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
stamp="$(date +%Y%m%d-%H%M%S)"
backups=()

# Runs a command, or nothing on a dry run (the lines printed say what it would do).
run() {
  if [ "$dry" = 0 ]; then
    "$@"
  fi
}

if [ "$dry" = 1 ]; then
  echo "Dry run: nothing is changed."
else
  # One run at a time per home folder: two at once could pick the same backup name, and the
  # second's mv would replace the first's backup with the link the first just made.
  # mkdir is atomic, so only one run gets the folder.
  lock="$HOME/.dotfiles-install.lock"
  if ! mkdir "$lock" 2>/dev/null; then
    echo "error: another install.sh is running for this home folder." >&2
    echo "If none is, a stopped run left $lock behind: remove it and try again." >&2
    exit 1
  fi
  trap 'rmdir "$lock"; [ -z "${tmp:-}" ] || rm -rf "$tmp"' EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
fi

# A name for a backup of $1 that nothing has yet: <name>.bak-<date>, then .1, .2...
# (two runs in the same second must not reuse one).
backup_path() {
  local path="$1.bak-$stamp" n=1
  while [ -e "$path" ] || [ -L "$path" ]; do
    path="$1.bak-$stamp.$n"
    n=$((n + 1))
  done
  echo "$path"
}

# link <path relative to the repo and to $HOME>
link() {
  local src="$repo/$1" dest="$HOME/$1" bak
  # Already the repo's file: a link to it, by whatever path, or the file itself when a folder
  # above it (such as ~/.zsh) links into the repo. Removing it then would remove the repo's file.
  if [ -e "$dest" ] && [ "$src" -ef "$dest" ]; then
    echo "ok       ~/$1"
    return
  fi
  if [ -L "$dest" ] || [ -e "$dest" ]; then
    if [ -f "$dest" ] && [ ! -L "$dest" ] && cmp -s "$src" "$dest"; then
      echo "replace  ~/$1 (same as the repo's)"
      run rm "$dest"
    else
      bak="$(backup_path "$dest")"
      echo "backup   ~/$1 -> ~${bak#"$HOME"}"
      run mv "$dest" "$bak"
      backups+=("~${bak#"$HOME"}")
    fi
  fi
  [ -d "$(dirname "$dest")" ] || run mkdir -p "$(dirname "$dest")"
  run ln -s "$src" "$dest"
  echo "link     ~/$1 -> $src"
}

files=(.zshenv .zprofile .zshrc)
for f in "$repo"/.zsh/*.zsh; do
  files+=(".zsh/$(basename "$f")")
done
for f in "${files[@]}"; do
  link "$f"
done

if [ "$brew" = 1 ]; then
  brew_bin=""
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew /home/linuxbrew/.linuxbrew/bin/brew; do
    if [ -x "$b" ]; then
      brew_bin="$b"
      break
    fi
  done
  if [ -z "$brew_bin" ]; then
    echo "install  Homebrew (its installer may ask for your password)"
    if [ "$dry" = 0 ]; then
      /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
    fi
    for b in /opt/homebrew/bin/brew /usr/local/bin/brew /home/linuxbrew/.linuxbrew/bin/brew; do
      if [ -x "$b" ]; then
        brew_bin="$b"
        break
      fi
    done
  fi
  if [ -n "$brew_bin" ]; then
    echo "bundle   $repo/Brewfile"
    run "$brew_bin" bundle --file "$repo/Brewfile"
    if [ "$apps" = 1 ]; then
      echo "bundle   $repo/Brewfile.apps"
      run "$brew_bin" bundle --file "$repo/Brewfile.apps"
    fi
  elif [ "$dry" = 0 ]; then
    echo "error: Homebrew didn't install; see the messages above" >&2
    exit 1
  fi
fi

if [ "$skills" = 1 ]; then
  if ! command -v python3 >/dev/null 2>&1; then
    echo "error: --skills needs python3 (3.9 or later)" >&2
    exit 1
  fi
  convert=(python3 "$repo/scripts/convert-skill.py" --global)
  [ "$dry" = 1 ] && convert+=(--dry-run)
  skill_dirs=()
  for d in "$repo"/skills/*/; do
    [ -f "$d/SKILL.md" ] && skill_dirs+=("${d%/}")
  done
  # Codex and Claude Code get links to the folders here, so later edits need no re-run.
  # Kiro ignores linked skills and gets copies; --force replaces the copies an earlier run made.
  # Each agent's copy of the rule gets a Command section of its own: this clone's
  # convert-skill.py with the agent's name, so it runs as written and downloads nothing.
  # A private folder; convert-skill.py keeps a block whose text is unchanged, whatever
  # file it came from.
  tmp="$(mktemp -d)"
  [ "$dry" = 1 ] && trap 'rm -rf "$tmp"' EXIT
  for agent in codex claude kiro; do
    mkdir "$tmp/$agent"
    python3 - "$repo" "$agent" "$repo/scripts/sync-skills-rule.md" "$tmp/$agent/sync-skills-rule.md" <<'PY'
import re, shlex, sys
repo, agent, src, dest = sys.argv[1:]
text = open(src, encoding="utf-8").read()
command = (
    "## Command\n\n"
    "Run this from the project root. It is this machine's copy of `convert-skill.py`, so nothing is downloaded:\n\n"
    f"```sh\npython3 {shlex.quote(repo + '/scripts/convert-skill.py')} --sync --target {agent}\n```\n\n"
)
text, n = re.subn(r"## Command\n.*?(?=^## )", lambda _m: command, text, count=1, flags=re.S | re.M)
if n != 1:
    sys.exit(f"error: no '## Command' section in {src}")
open(dest, "w", encoding="utf-8").write(text)
PY
    force=()
    [ "$agent" = kiro ] && force=(--force)
    echo "skills   for $agent"
    "${convert[@]}" --target "$agent" ${force[@]+"${force[@]}"} "${skill_dirs[@]}"
    dry_flag=()
    [ "$dry" = 1 ] && dry_flag=(--dry-run)
    if [ "$agent" = claude ]; then
      # Claude Code runs the same sync as a SessionStart hook, so it needs no rule.
      python3 "$repo/scripts/sync-skills-hook.py" install ${dry_flag[@]+"${dry_flag[@]}"}
    elif [ "$agent" = codex ]; then
      # Codex gets the hook too, but runs it only once trusted, so the rule stays until you remove it.
      python3 "$repo/scripts/sync-skills-hook.py" install codex "$tmp/codex/sync-skills-rule.md" \
        ${dry_flag[@]+"${dry_flag[@]}"}
    else
      "${convert[@]}" --target "$agent" ${force[@]+"${force[@]}"} --as rule "$tmp/$agent/sync-skills-rule.md"
    fi
    # After the hook's install, which may delete a CLAUDE.md that held only the sync-skills rule.
    "${convert[@]}" --target "$agent" ${force[@]+"${force[@]}"} --as rule "$repo/scripts/documents-rule.md"
    "${convert[@]}" --target "$agent" ${force[@]+"${force[@]}"} --as rule "$repo/scripts/python-checks-rule.md"
  done
fi

if [ "$claude" = 1 ]; then
  # Only the native install: ~/.local/bin/claude, a link into ~/.local/share/claude/versions.
  # The Claude app updates itself and the copy of Claude Code inside it, never this one. Other
  # installs have their own updater: Homebrew's with brew upgrade, not claude update.

  # Where a chain of links ends, without readlink -f (older macOS lacks it).
  resolve_link() {
    local path="$1" to n=0
    while [ -L "$path" ] && [ "$n" -lt 40 ]; do
      to="$(readlink "$path")"
      case "$to" in
        /*) path="$to" ;;
        *) path="$(dirname "$path")/$to" ;;
      esac
      n=$((n + 1))
    done
    echo "$path"
  }

  # The same path with no "..", "." or linked folders in it, so "bin/../share" compares as
  # "share". A missing folder leaves the path as it is.
  physical() {
    local dir
    if dir="$(cd "$(dirname "$1")" 2>/dev/null && pwd -P)"; then
      echo "$dir/$(basename "$1")"
    else
      echo "$1"
    fi
  }

  native="$HOME/.local/bin/claude"
  native_target=""
  [ -L "$native" ] && native_target="$(physical "$(resolve_link "$native")")"
  home="$(cd "$HOME" && pwd -P)"
  on_path="$(command -v claude 2>/dev/null || true)"
  case "$native_target" in
    "$home/.local/share/claude/versions/"*)
      if [ -f "$native_target" ] && [ -x "$native_target" ]; then
        echo "update   Claude Code $("$native" --version 2>/dev/null | head -n 1) (~/.local/bin/claude)"
        run "$native" update
        if [ -n "$on_path" ] && [ "$on_path" != "$native" ]; then
          echo "note     the claude on your PATH is $on_path, not this one; it was not updated"
        fi
      else
        echo "skip     Claude Code: ~/.local/bin/claude points to ~${native_target#"$home"}, which is missing."
        echo "         Install Claude Code again: https://claude.com/claude-code"
      fi
      ;;
    *)
      if [ -n "$on_path" ]; then
        echo "skip     Claude Code: $on_path is not the native install."
        case "$(resolve_link "$on_path")" in
          */homebrew/* | */Homebrew/* | */Caskroom/* | */Cellar/* | */linuxbrew/*)
            echo "         It came from Homebrew: brew upgrade --cask claude-code" ;;
          *) echo "         Update it the way you installed it." ;;
        esac
      else
        echo "skip     Claude Code: not installed (https://claude.com/claude-code)"
      fi
      ;;
  esac
fi

if [ "${#backups[@]}" -gt 0 ]; then
  echo
  echo "Your earlier files were kept:"
  for b in "${backups[@]}"; do
    echo "  $b"
  done
  echo "Lines that belong to this machine only (nvm, acme.sh, Kiro...) go in ~/.zshrc.local,"
  echo "which ~/.zshrc loads. Compare with: diff ~/.zshrc <backup>"
fi
if [ "$dry" = 0 ]; then
  echo
  echo "Done. Open a new terminal to use them."
fi

#!/usr/bin/env bash
# Links this repo's shell files into your home folder. Safe to run again.
#
#   ./install.sh             link the files
#   ./install.sh --dry-run   say what it would do, change nothing
#   ./install.sh --brew      also install Homebrew if missing, then the Brewfile
#   ./install.sh --apps      also the apps in Brewfile.apps (macOS; implies --brew)
#   ./install.sh --skills    also install or update this repo's skills for Codex,
#                            Claude Code and Kiro, the sync-skills rule for Codex
#                            and Kiro, and its SessionStart hook for Claude Code
#
# A file already in your home folder is never overwritten: if it differs from the
# repo's, it is renamed to <name>.bak-<date> first. Works with macOS's bash 3.2.
set -euo pipefail

dry=0
brew=0
apps=0
skills=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) dry=1 ;;
    --brew) brew=1 ;;
    --apps) brew=1 apps=1 ;;
    --skills) skills=1 ;;
    -h | --help)
      sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'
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
  # The rule's command reads --target <target>. Each agent's copy gets its own name filled
  # in, and loses the line that says to replace it, so the command runs as written.
  # A fixed folder: the rule's block records the file it came from, and a new random name
  # each run would make every run rewrite the block.
  tmp="${TMPDIR:-/tmp}"
  tmp="${tmp%/}/dotfiles-install-rule"
  rm -rf "$tmp"
  mkdir -p "$tmp"
  [ "$dry" = 1 ] && trap 'rm -rf "$tmp"' EXIT
  for agent in codex claude kiro; do
    mkdir "$tmp/$agent"
    sed -e '/^Replace `<target>`/{N;d;}' -e "s/<target>/$agent/g" "$repo/scripts/sync-skills-rule.md" \
      >"$tmp/$agent/sync-skills-rule.md"
    force=()
    [ "$agent" = kiro ] && force=(--force)
    echo "skills   for $agent"
    "${convert[@]}" --target "$agent" ${force[@]+"${force[@]}"} "${skill_dirs[@]}"
    if [ "$agent" = claude ]; then
      # Claude Code runs the same sync as a SessionStart hook, so it needs no rule.
      dry_flag=()
      [ "$dry" = 1 ] && dry_flag=(--dry-run)
      python3 "$repo/scripts/sync-skills-hook.py" install ${dry_flag[@]+"${dry_flag[@]}"}
    else
      "${convert[@]}" --target "$agent" ${force[@]+"${force[@]}"} --as rule "$tmp/$agent/sync-skills-rule.md"
    fi
  done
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

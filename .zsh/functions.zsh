# tree fallback if not installed
tree() {
  if whence -p tree >/dev/null 2>&1; then
    command tree "$@"
  else
    find . -print | sed -e 's;[^/]*/;│   ;g;s;│   \([^│]\);├── \1;'
  fi
}

# disk-usage [FOLDER]: what fills a folder or the disk, biggest first, in ncdu or gdu; a plain list
# when neither is installed.
#
#   disk-usage                   browse the current folder (arrows move, d deletes for good, q quits)
#   disk-usage /                 browse the whole disk
#   disk-usage --list ~          print the biggest entries and stop
#   disk-usage --deleted         deleted files that a running program still keeps on the disk
#
# The script is the leftover-cleaner skill's, found through this file's link into the clone.
_disk_usage_script=${${(%):-%x}:A:h:h}/skills/leftover-cleaner/scripts/disk_usage.py
disk-usage() {
  python3 -I "$_disk_usage_script" "$@"
}

# d COMMAND [args...]: run the current project's do.sh, as in d up, d test login, d reset.
# templates/do.sh is a starting point to copy into a project.
d() {
  ./do.sh "$@"
}

# claude-as PROFILE [args...]: run Claude Code as a separate local profile, with its own sign-in,
# settings, history and MCP servers. Plain `claude` stays your main setup (~/.claude).
#
#   claude-as work               start Claude Code as the profile "work" (made on first use)
#   claude-as work auth login    sign it in; claude-as work auth status --json checks it
#   claude-as work -p "hi"       every argument after the name goes to claude unchanged
#   claude-as                    list the profiles
#
# A profile is the folder ~/.claude-profiles/NAME/cli (CLAUDE_AS_HOME moves the parent), private
# to you and empty at first: nothing is linked to or copied from ~/.claude. It refuses to start
# when one of those folders others can open, or when a link anywhere inside leads to ~/.claude. Claude Code keeps each
# folder's sign-in apart in the Keychain. ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN and
# CLAUDE_CODE_OAUTH_TOKEN are left out, since any of them would replace the profile's sign-in.
claude-as() {
  emulate -L zsh
  local root=${CLAUDE_AS_HOME:-$HOME/.claude-profiles}
  if (( $# == 0 )); then
    print -u2 "usage: claude-as PROFILE [claude arguments...]"
    local -a found=($root/*/cli(N/:h:t))
    (( $#found )) && print -u2 "profiles: ${(j:, :)found}" || print -u2 "no profiles yet in $root"
    return 2
  fi
  local name=$1
  shift
  if [[ ! $name =~ '^[a-z0-9][a-z0-9_-]{0,31}$' || $name == default ]]; then
    print -u2 "claude-as: '$name' isn't a profile name (a-z, 0-9, - and _, at most 32, not 'default')"
    return 2
  fi
  local claude_bin
  claude_bin=$(whence -p claude) || { print -u2 "claude-as: Claude Code isn't installed"; return 127; }

  # Create the folders private, and never follow a link: the profile must not be another folder,
  # such as ~/.claude, under a different name. Folders made earlier, by hand or by another tool,
  # must be private too.
  zmodload -F zsh/stat b:zstat 2>/dev/null || { print -u2 "claude-as: needs zsh's stat module"; return 1; }
  local dir=$root/$name/cli d
  local -a mode
  for d in $root $root/$name $dir; do
    if [[ -L $d ]]; then
      print -u2 "claude-as: $d is a link; a profile must be a folder of its own"
      return 1
    fi
    if [[ ! -d $d ]]; then
      mkdir -m 700 -- $d || return 1
    fi
    zstat -A mode +mode -- $d || return 1
    if (( mode[1] & 8#077 )); then
      print -u2 "claude-as: others can open $d; make it yours alone with: chmod 700 ${(q)d}"
      return 1
    fi
  done

  # A link anywhere in the profile could write through to the main setup. ** doesn't enter linked
  # folders, so each link is checked where it is, and a loop can't trap the search. A link to a
  # folder above ~/.claude (such as ~) counts too: ~/.claude is reachable through it. ~/.claude and
  # ~/.claude.json may be links themselves, so both where they are and where they lead count.
  local -a main=(${HOME:A}/.claude ${HOME:A}/.claude.json)
  main+=(${main[1]:A} ${main[2]:A})
  local link to m
  for link in $dir/**/*(ND@); do
    to=${link:A}
    for m in ${(u)main}; do
      if [[ $to == $m || $to == $m/* || $m == $to/* || $to == / ]]; then
        print -u2 "claude-as: $link links to your main setup ($to); remove it to keep $name separate"
        return 1
      fi
    done
  done

  env -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN -u CLAUDE_CODE_OAUTH_TOKEN \
    CLAUDE_CONFIG_DIR=$dir $claude_bin "$@"
}

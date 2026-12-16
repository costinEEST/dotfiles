# Secrets (API keys, tokens) kept out of the shell's environment. macOS only.
# An exported secret is readable by every process this shell starts, including a malicious
# npm install script: https://hugovk.dev/blog/2025/secrets-in-env-vars/
# Here a secret lives in the login Keychain, under the service "dotfiles-env", and becomes an
# environment variable only for the command that needs it (and the processes that command starts).
#
#   secret-add NAME                store NAME; macOS asks you every time it is read
#   pbpaste | secret-add NAME      the same, with the value from a pipe
#   secret-add --no-confirm NAME   store NAME readable by `security` without asking (weaker)
#   with-secrets NAME... -- cmd    run cmd with NAME set for it alone
#   secret-get NAME                print NAME
#   secret-list                    the names stored (never the values)
#   secret-rm NAME                 delete NAME
#
# Running secret-add again on an existing NAME changes its value in place and keeps its access
# list, whatever made it (--no-confirm, an earlier version of this file, a click on Always Allow).
# secret-list marks the secrets read without asking; secret-rm and secret-add again to change one.

typeset -g SECRETS_SERVICE=dotfiles-env

_secret_check() {
  if [[ $OSTYPE != darwin* ]]; then
    print -u2 "secret: needs the macOS Keychain"
    return 1
  fi
  zmodload -F zsh/parameter p:parameters 2>/dev/null
  if [[ ! $1 =~ '^[A-Za-z][A-Za-z0-9_]*$' ]]; then
    # A leading _ is refused too: with-secrets' own variables start with one.
    print -u2 "secret: '$1' isn't a valid name (a letter, then letters, digits or _)"
    return 2
  fi
  if [[ ${parameters[$1]} == *special* || ${parameters[$1]} == *readonly* ]]; then
    print -u2 "secret: '$1' is one of zsh's own variables; pick another name"
    return 2
  fi
}

_secret_exists() {
  security find-generic-password -s $SECRETS_SERVICE -a "$1" >/dev/null 2>&1
}

# Reads the value: twice, unseen, at a terminal; all of a pipe (pbpaste | secret-add NAME), which
# must be one line. Refuses an empty value, so pressing Enter or Ctrl-D never replaces a secret
# with nothing, and a multiline paste, so it never replaces one with its first line.
_secret_read() {
  local first second
  if [[ -t 0 ]]; then
    IFS= read -rs "first?Value for $1: " || first=
    print -u2
    if [[ -n $first ]]; then
      IFS= read -rs "second?Again: " || second=
      print -u2
      if [[ $first != "$second" ]]; then
        print -u2 "secret: the two values differ; nothing changed"
        return 1
      fi
    fi
  else
    # -d '' reads to the end of the pipe, or stops at a NUL byte and returns 0.
    if IFS= read -r -d '' first; then
      print -u2 "secret: the value has a NUL byte; nothing changed"
      return 1
    fi
    first=${first%$'\n'}
    first=${first%$'\r'}
    if [[ $first == *[$'\n\r']* ]]; then
      print -u2 "secret: the value has more than one line; nothing changed"
      return 1
    fi
  fi
  if [[ -z $first ]]; then
    print -u2 "secret: empty value; nothing changed"
    return 1
  fi
  print -rn -- "$first"
}

secret-add() {
  setopt localoptions noxtrace
  local confirm=1 update=0 value
  if [[ $1 == --no-confirm ]]; then
    confirm=0
    shift
  fi
  if (( $# != 1 )); then
    print -u2 "usage: secret-add [--no-confirm] NAME"
    return 2
  fi
  _secret_check "$1" || return
  if _secret_exists "$1"; then
    if (( ! confirm )); then
      print -u2 "secret: $1 exists and keeps its access setting. To change it: secret-rm $1, then secret-add --no-confirm $1"
      return 2
    fi
    update=1
  fi
  value=$(_secret_read "$1") || return
  # The value goes to security on stdin, through zsh's own printf: it is never on a command line.
  # In security -i, a double-quoted word takes \\ and \" for a backslash and a quote.
  value=${value//\\/\\\\}
  value=${value//\"/\\\"}
  local cmd
  if (( update )); then
    # -U changes the value in place and keeps the item's access list.
    cmd="add-generic-password -U -s $SECRETS_SERVICE -a $1"
  else
    # -T "" trusts no app, not even security itself, so every read asks you.
    cmd="add-generic-password -s $SECRETS_SERVICE -a $1 -l \"$SECRETS_SERVICE: $1\""
    (( confirm )) && cmd+=' -T ""'
  fi
  # security -i reads a line into a 4096-byte buffer and runs a longer one as several commands,
  # the first with the value cut short. Count bytes, not characters, and refuse such a line.
  local line
  printf -v line '%s -w "%s"' "$cmd" "$value"
  if (( $(setopt nomultibyte; print ${#line}) > 4000 )); then
    print -u2 "secret: the value is too long for the Keychain's command line (keep it under about 3,900 bytes); nothing changed"
    return 1
  fi
  print -r -- "$line" | security -i || return
  if ! _secret_exists "$1"; then
    print -u2 "secret: the Keychain didn't save $1"
    return 1
  fi
  if (( update )); then
    local rows
    rows=$(_secret_access) || { print -u2 "secret: $1 changed; couldn't check whether it asks before each read"; return 0; }
    if [[ $'\n'$rows$'\n' != *$'\n'"$1"$'\tasks\n'* ]]; then
      print -u2 "secret: $1 changed, but it may be read without asking (see secret-list). To make it ask: secret-rm $1, then secret-add $1"
    fi
  fi
}

secret-get() {
  setopt localoptions noxtrace
  if (( $# != 1 )); then
    print -u2 "usage: secret-get NAME"
    return 2
  fi
  _secret_check "$1" || return
  # -g, not -w: -w prints a value with a tab or a non-ASCII character as bare hex, which can't be
  # told from a value that is hex. -g writes `password: "VALUE"` or `password: 0xHEX  "..."` to stderr.
  local out hex i
  if ! out=$(security find-generic-password -s $SECRETS_SERVICE -a "$1" -g 2>&1 >/dev/null); then
    print -u2 "secret: no secret named $1, or access was denied (add it with: secret-add $1)"
    return 1
  fi
  out=${out#*$'\n'password: } # skip any lines before it; a value has no newline
  [[ $out == password:\ * ]] && out=${out#password: }
  if [[ $out == 0x* ]]; then
    hex=${${out#0x}%%[^0-9A-Fa-f]*}
    for (( i = 1; i < ${#hex}; i += 2 )); do
      printf "\\x${hex[i,i+1]}"
    done
  else
    out=${out#\"}
    print -rn -- "${out%\"}"
  fi
  [[ -t 1 ]] && print # end the line at a terminal; $(secret-get NAME) gets the value alone
  return 0
}

with-secrets() {
  local -a _ws_names=()
  while (( $# )) && [[ $1 != -- ]]; do
    _ws_names+=("$1")
    shift
  done
  [[ $1 == -- ]] && shift
  if (( ! ${#_ws_names} || ! $# )); then
    print -u2 "usage: with-secrets NAME... -- command [args...]"
    return 2
  fi
  # A subshell: the variables die with it, and the parent shell never has them.
  (
    local _ws_i
    # Off for the whole command, which may be a zsh function: a trace would print the values.
    setopt noxtrace
    local -a _ws_values=()
    # Every value is read before any is exported, so no lookup sees an earlier secret.
    for _ws_i in {1..${#_ws_names}}; do
      _secret_check "${_ws_names[_ws_i]}" || exit
      _ws_values[_ws_i]=$(secret-get "${_ws_names[_ws_i]}") || exit
    done
    for _ws_i in {1..${#_ws_names}}; do
      export "${_ws_names[_ws_i]}=${_ws_values[_ws_i]}"
    done
    unset _ws_values
    "$@"
  )
}

# NAME<TAB>asks, NAME<TAB>open or NAME<TAB>unknown, for every secret. "asks": every decrypt entry
# of its access list names no app, so nothing reads it without asking you. "open": one names an
# app, or any app. "unknown": no decrypt entry was found. Attributes and access lists only:
# without -d, dump-keychain prints no secret.
_secret_access() {
  local dump
  if ! dump=$(security dump-keychain -a 2>/dev/null) || [[ -z $dump ]]; then
    print -u2 "secret: couldn't read the Keychain's list of items"
    return 1
  fi
  print -r -- "$dump" | awk -v svc="\"svce\"<blob>=\"$SECRETS_SERVICE\"" '
    function done_item() {
      if (ours && acct != "") print acct "\t" (open ? "open" : seen ? "asks" : "unknown")
      ours = 0; acct = ""; open = 0; seen = 0; dec = 0
    }
    /^keychain: / { done_item() }
    index($0, svc) { ours = 1 }
    /"acct"<blob>="/ { acct = $0; sub(/.*"acct"<blob>="/, "", acct); sub(/"$/, "", acct) }
    /^ +authorizations / { dec = / decrypt( |$)/ }
    dec && /^ +applications/ { seen = 1; if ($0 !~ /applications \(0\):/) open = 1; dec = 0 }
    END { done_item() }' | sort -u
}

secret-list() {
  [[ $OSTYPE == darwin* ]] || { print -u2 "secret: needs the macOS Keychain"; return 1; }
  local rows name access
  rows=$(_secret_access) || return
  [[ -n $rows ]] || return 0
  print -r -- "$rows" | while IFS=$'\t' read -r name access; do
    case $access in
      asks) print -r -- "$name" ;;
      open) print -r -- "$name  (read without asking; to fix: secret-rm $name, then secret-add $name)" ;;
      *) print -r -- "$name  (access rule not recognised; check it in Keychain Access)" ;;
    esac
  done
}

secret-rm() {
  if (( $# != 1 )); then
    print -u2 "usage: secret-rm NAME"
    return 2
  fi
  _secret_check "$1" || return
  security delete-generic-password -s $SECRETS_SERVICE -a "$1" >/dev/null 2>&1 || {
    print -u2 "secret: no secret named $1"
    return 1
  }
}

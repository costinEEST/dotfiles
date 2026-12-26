#!/bin/sh
# Short names for this project's container commands: ./do.sh up, ./do.sh test login...
# Uses Podman when it is installed, else Docker. ENGINE=docker ./do.sh up picks one.

# Change these two for the project: the compose service to work in, and its test command.
service=app
run_tests() { compose exec "$service" npm test -- "$@"; }

if [ -z "$ENGINE" ]; then
  if command -v podman >/dev/null 2>&1; then ENGINE=podman; else ENGINE=docker; fi
fi
compose() { "$ENGINE" compose "$@"; }

cd "$(dirname "$0")" || exit 1
cmd=$1
[ $# -gt 0 ] && shift

case "$cmd" in
  up)   compose up -d "$@" ;;
  down) compose down ;;
  logs) compose logs -f "$@" ;;
  sh)   compose exec "$service" sh ;;
  test) run_tests "$@" ;;
  reset)
    # Ask at the terminal itself, so that a script or a piped "y" can't answer.
    if ! { printf 'Delete the containers and volumes (databases included), then rebuild? [y/N] ' >/dev/tty; } 2>/dev/null; then
      echo "reset deletes volumes, so it needs a person at a terminal. Nothing changed." >&2
      exit 1
    fi
    read -r answer </dev/tty || answer=  # an answer cut short is not a yes
    case "$answer" in
      y | Y) compose down -v && compose up -d --build ;;
      *) echo "Nothing changed." >&2; exit 1 ;;
    esac
    ;;
  *)
    echo "Usage: ./do.sh up|down|logs|sh|test|reset" >&2
    exit 2
    ;;
esac

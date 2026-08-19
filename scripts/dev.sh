#!/usr/bin/env bash
# Small helper for the local docker compose stack and the Python checks.
#
# Usage:
#   scripts/dev.sh up      [docker compose up --build args...]
#   scripts/dev.sh down    [docker compose down args...]
#   scripts/dev.sh logs    [docker compose logs -f args...]
#   scripts/dev.sh test    [pytest args...]
#   scripts/dev.sh lint    (ruff check + ruff format --check)

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

usage() {
  cat <<'EOF'
Usage: scripts/dev.sh <command> [args...]

Commands:
  up      Build and start the full stack (postgres, media-api, search-api,
          torrent-worker, player) in the foreground.
  down    Stop the stack and remove its containers.
  logs    Follow logs for all services, or for the services named in args.
  test    Run the Python test suite (pytest).
  lint    Run ruff check and ruff format --check.

Before first use, copy .env.example to .env and set TMDB_BEARER_TOKEN.
EOF
}

require_env_file() {
  if [ ! -f "$ROOT_DIR/.env" ]; then
    echo "warning: no .env file found; copy .env.example to .env first (compose will fall back to its built-in defaults)." >&2
  fi
}

cmd_up() {
  require_env_file
  docker compose up --build "$@"
}

cmd_down() {
  docker compose down "$@"
}

cmd_logs() {
  docker compose logs -f "$@"
}

cmd_test() {
  if [ -x "$ROOT_DIR/.venv/bin/pytest" ]; then
    "$ROOT_DIR/.venv/bin/pytest" -q "$@"
  else
    python3 -m pytest -q "$@"
  fi
}

cmd_lint() {
  local ruff="$ROOT_DIR/.venv/bin/ruff"
  if [ ! -x "$ruff" ]; then
    ruff=ruff
  fi
  "$ruff" check .
  "$ruff" format --check .
}

command="${1:-}"
[ $# -gt 0 ] && shift || true

case "$command" in
  up) cmd_up "$@" ;;
  down) cmd_down "$@" ;;
  logs) cmd_logs "$@" ;;
  test) cmd_test "$@" ;;
  lint) cmd_lint "$@" ;;
  -h|--help|help|"") usage ;;
  *)
    echo "Unknown command: $command" >&2
    usage
    exit 1
    ;;
esac

#!/usr/bin/env bash
# One-command installer for macOS and Linux.
#   ./install.sh            -> Python virtualenv (no Docker needed)
#   ./install.sh --docker   -> build and start the container instead
set -euo pipefail
cd "$(dirname "$0")"

say() { printf '%s\n' "$*"; }
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

USE_DOCKER=0
for arg in "$@"; do
  case "$arg" in
    --docker) USE_DOCKER=1 ;;
    -h|--help) sed -n '2,4p' "$0"; exit 0 ;;
    *) die "unknown option: $arg" ;;
  esac
done

if [ "$USE_DOCKER" -eq 1 ]; then
  command -v docker >/dev/null 2>&1 || die "Docker is not installed. Run ./install.sh without --docker instead."
  [ -f .env ] || { cp .env.example .env; say "Created .env - fill in your Telegram credentials, then run this again."; exit 1; }
  docker compose build
  say "Logging in to Telegram inside the container (one time)..."
  docker compose run --rm -it gateway python -m tgbridge login
  docker compose up -d
  say "Running. Open http://127.0.0.1:8788"
  exit 0
fi

PY=""
for candidate in python3.13 python3.12 python3.11 python3.10 python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then
    if "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)' 2>/dev/null; then
      PY="$candidate"; break
    fi
  fi
done
[ -n "$PY" ] || die "Python 3.10 or newer is required. Install it from https://www.python.org/downloads/"

say "Using $($PY --version)"
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet -r requirements.txt
say "Dependencies installed."

if [ ! -f .env ]; then
  say ""
  say "Next: your Telegram api_id and api_hash. They are written to .env on this"
  say "computer only (permissions 600) and are never sent anywhere else."
  .venv/bin/python -m tgbridge setup
else
  say ".env already exists - keeping it. To change it, delete it and run this again."
fi

say ""
say "Done. Start it with:   ./run.sh"
say "Then open:             http://127.0.0.1:8788"

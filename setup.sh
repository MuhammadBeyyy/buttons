#!/usr/bin/env bash
# One-time setup for MPC Ummah Opportunity Manager (macOS / Linux).
# Creates a private Python environment in .venv, installs MPC OMA into it,
# and initialises the local database. Nothing is installed system-wide.
set -euo pipefail
cd "$(dirname "$0")"

PY=""
for candidate in python3.13 python3.12 python3.11 python3; do
  if command -v "$candidate" >/dev/null 2>&1; then
    if "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
      PY="$candidate"
      break
    fi
  fi
done

if [ -z "$PY" ]; then
  echo "MPC OMA needs Python 3.11 or newer."
  echo "On macOS install it with Homebrew:  brew install python@3.12"
  echo "or download it from https://www.python.org/downloads/macos/"
  exit 1
fi

echo "Using $($PY --version)"
if [ ! -d .venv ]; then
  "$PY" -m venv .venv
fi
./.venv/bin/python -m pip install --quiet --upgrade pip
./.venv/bin/python -m pip install --quiet -e ".[dev]"
./.venv/bin/oma init

cat <<'EOF'

MPC OMA is installed.

Run it from this folder with:
    ./oma help

Or activate the environment once per terminal session and use plain "oma":
    source .venv/bin/activate
    oma help
EOF

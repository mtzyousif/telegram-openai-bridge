#!/usr/bin/env bash
# Start the gateway from a source checkout.
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
if [ -x .venv/bin/python ]; then
  exec .venv/bin/python -m tgbridge serve "$@"
fi
exec python3 -m tgbridge serve "$@"

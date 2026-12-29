#!/bin/bash
set -eu
cd "$(dirname "$0")"
umask 077
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
if [ "${1:-live}" != demo ] && ! .venv/bin/python -c 'import zstandard' 2>/dev/null; then
  .venv/bin/python -m pip install --disable-pip-version-check --retries 1 -r requirements.txt || echo "Reading uncompressed JSONL only for now"
fi
exec .venv/bin/python main.py "$@" --open

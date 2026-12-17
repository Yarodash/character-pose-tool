#!/bin/sh
set -e
cd "$(dirname "$0")"
PY=python3
$PY -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "Python 3.11 or newer is needed"; exit 1; }
[ -x .venv/bin/python ] || $PY -m venv .venv
[ -f .venv/ready ] || { .venv/bin/python -m pip install -q -r requirements.txt && touch .venv/ready; }
FLOW_OPEN=1 exec .venv/bin/python app.py

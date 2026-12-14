#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
    if command -v uv >/dev/null; then
        uv venv --python "${PYTHON:-3.12}" .venv
    else
        "${PYTHON:-python3}" -m venv .venv
    fi
fi
if command -v uv >/dev/null; then
    uv pip install --python .venv/bin/python -r requirements.txt
else
    .venv/bin/python -m pip install -r requirements.txt
fi
.venv/bin/python doctor.py
echo "Ready. From the repository root run studio/.venv/bin/python studio/server.py --open"

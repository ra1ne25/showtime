#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
    echo "Studio is not installed. From the repository root run ./studio/setup.sh" >&2
    exit 1
fi
.venv/bin/python doctor.py
exec .venv/bin/python -c 'import server, webbrowser; url = server.ensure_server(); print(url); webbrowser.open(url)'

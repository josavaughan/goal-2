#!/usr/bin/env bash
# Launcher for Bazzite (and other Linux). Sets itself up the first time it runs.
set -e
cd "$(dirname "$(readlink -f "$0")")"

VENV="$HOME/.local/share/ai-chatter/venv"
if [ ! -x "$VENV/bin/python" ]; then
    echo "First run: setting up (about a minute)..."
    mkdir -p "$(dirname "$VENV")"
    python3 -m venv "$VENV"
    "$VENV/bin/pip" install -q --upgrade pip
    "$VENV/bin/pip" install -q -r requirements.txt
    echo "Setup done."
fi

if [ -z "$OPENAI_API_KEY" ] && [ -f openai_key.txt ]; then
    OPENAI_API_KEY="$(tr -d '[:space:]' < openai_key.txt)"
    export OPENAI_API_KEY
fi

exec "$VENV/bin/python" chatter.py "$@"

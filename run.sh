#!/usr/bin/env bash
# Start NyayaQuant and open it in your browser (set ANTHROPIC_API_KEY first to enable Claude)
cd "$(dirname "$0")"
PY=$(command -v python3 || command -v python)
exec "$PY" run.py

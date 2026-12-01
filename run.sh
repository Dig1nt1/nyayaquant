#!/usr/bin/env bash
# Start NyayaQuant on http://localhost:8000  (set ANTHROPIC_API_KEY first to enable Claude)
set -e
cd "$(dirname "$0")"
[ -f artifacts/cases.parquet ] || { echo "artifacts missing: run scripts/fetch_ddl.py, build_dataset.py, train.py"; exit 1; }
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"

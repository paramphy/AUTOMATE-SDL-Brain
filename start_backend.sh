#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$ROOT/.venv/bin/python"

if [[ ! -x "$PYTHON" ]]; then
  echo "Python environment not found. Run ./setup_unix.sh first." >&2
  exit 1
fi

printf 'Starting FastAPI backend at http://127.0.0.1:8765\n'
printf 'Press Ctrl+C to stop the backend.\n'
exec "$PYTHON" "$ROOT/run_dashboard.py"

#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$ROOT/.venv/bin/python"
FRONTEND="$ROOT/frontend"
URL="http://127.0.0.1:8765"

if [[ ! -x "$PYTHON" ]]; then
  echo "Virtual environment not found. Run ./setup_unix.sh first." >&2
  exit 1
fi
if [[ ! -d "$FRONTEND/node_modules" ]]; then
  echo "Frontend dependencies not found. Run ./setup_unix.sh first." >&2
  exit 1
fi

cd "$FRONTEND"
npm run build
mkdir -p "$ROOT/data/logs"
if ! curl --silent --fail "$URL/api/health" >/dev/null 2>&1; then
  nohup "$PYTHON" "$ROOT/run_dashboard.py" >/dev/null 2>&1 &
  echo "$!" > "$ROOT/data/.dashboard_api.pid"
  sleep 2
fi

if command -v xdg-open >/dev/null 2>&1; then
  xdg-open "$URL" >/dev/null 2>&1 &
elif command -v open >/dev/null 2>&1; then
  open "$URL"
fi
printf 'Active Learning Workbench: %s\n' "$URL"

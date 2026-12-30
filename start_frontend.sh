#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
FRONTEND="$ROOT/frontend"

command -v npm >/dev/null 2>&1 || { echo "npm was not found. Install Node.js 20 or newer." >&2; exit 1; }
if [[ ! -d "$FRONTEND/node_modules" ]]; then
  echo "Frontend dependencies are missing. Run ./setup_unix.sh first." >&2
  exit 1
fi

cd "$FRONTEND"
printf 'Starting Vite frontend at http://127.0.0.1:5173\n'
printf 'API requests are proxied to http://127.0.0.1:8765. Press Ctrl+C to stop.\n'
npm run dev

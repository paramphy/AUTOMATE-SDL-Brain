#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"

if ! command -v node >/dev/null 2>&1; then
  echo "Node.js 20 or newer is required. Install it from https://nodejs.org/ and rerun this script." >&2
  exit 1
fi
NODE_MAJOR="$(node -p 'Number(process.versions.node.split(".")[0])')"
if [[ "$NODE_MAJOR" -lt 20 ]]; then
  echo "Node.js 20 or newer is required. Found $(node --version)." >&2
  exit 1
fi
command -v npm >/dev/null 2>&1 || { echo "npm was not found." >&2; exit 1; }

command -v python3.12 >/dev/null 2>&1 || { echo "Python 3.12 is required." >&2; exit 1; }
python3.12 -m venv "$ROOT/.venv"
PYTHON="$ROOT/.venv/bin/python"
"$PYTHON" -m pip install --upgrade pip setuptools wheel
"$PYTHON" -m pip install torch --index-url https://download.pytorch.org/whl/cpu
"$PYTHON" -m pip install -r "$ROOT/requirements.txt"
"$PYTHON" -m pip check

cd "$ROOT/frontend"
npm install
npm run build

printf '\nSetup complete. Edit config.yaml to match your CSV columns.\n'
printf 'Launch dashboard: %s/start_dashboard.sh\n' "$ROOT"
printf 'Enter the full candidate CSV path on the Candidate Pool or Overview page.\n'
printf 'Development: run ./start_backend.sh and ./start_frontend.sh in separate terminals.\n'
printf 'Development mode: run ./start_backend.sh and ./start_frontend.sh in separate terminals.\n'

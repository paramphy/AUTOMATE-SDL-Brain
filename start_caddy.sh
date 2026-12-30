#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
CONFIG="$ROOT/Caddyfile"

command -v caddy >/dev/null 2>&1 || {
  echo "Caddy was not found on PATH. Install Caddy first; see the Caddy installation section in README.md." >&2
  exit 1
}
if [[ ! -f "$CONFIG" ]]; then
  echo "Caddyfile not found: $CONFIG" >&2
  exit 1
fi

caddy validate --config "$CONFIG" --adapter caddyfile
printf 'Starting Caddy at http://127.0.0.1:8080\n'
printf 'Routes /api/* to FastAPI (8765) and all other paths to Vite (5173).\n'
exec caddy run --config "$CONFIG" --adapter caddyfile

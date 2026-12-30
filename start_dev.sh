#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
PYTHON="$ROOT/.venv/bin/python"
FRONTEND="$ROOT/frontend"
LOG_DIR="$ROOT/data/logs"
URL="http://127.0.0.1:8080"
BACKEND_URL="http://127.0.0.1:8765/api/health"
FRONTEND_URL="http://127.0.0.1:5173/"
PIDS=()

for tool in caddy npm curl; do
  command -v "$tool" >/dev/null 2>&1 || {
    echo "$tool was not found on PATH." >&2
    exit 1
  }
done
if [[ ! -x "$PYTHON" ]]; then
  echo "Python environment not found. Run ./setup_unix.sh first." >&2
  exit 1
fi
if [[ ! -d "$FRONTEND/node_modules" ]]; then
  echo "Frontend dependencies are missing. Run ./setup_unix.sh first." >&2
  exit 1
fi

mkdir -p "$LOG_DIR"

cleanup() {
  trap - EXIT INT TERM
  for pid in "${PIDS[@]}"; do
    kill "$pid" 2>/dev/null || true
  done
  for pid in "${PIDS[@]}"; do
    wait "$pid" 2>/dev/null || true
  done
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

"$ROOT/start_backend.sh" >"$LOG_DIR/dev_backend.log" 2>&1 &
PIDS+=("$!")
"$ROOT/start_frontend.sh" >"$LOG_DIR/dev_frontend.log" 2>&1 &
PIDS+=("$!")
"$ROOT/start_caddy.sh" >"$LOG_DIR/dev_caddy.log" 2>&1 &
PIDS+=("$!")

READY=0
for attempt in $(seq 1 30); do
  BACKEND_READY=0
  FRONTEND_READY=0
  CADDY_READY=0

  if curl --silent --fail "$BACKEND_URL" >/dev/null 2>&1; then
    BACKEND_READY=1
  fi
  if curl --silent --fail "$FRONTEND_URL" >/dev/null 2>&1; then
    FRONTEND_READY=1
  fi
  if [[ "$BACKEND_READY" -eq 1 && "$FRONTEND_READY" -eq 1 ]] &&
     curl --silent --fail "$URL/" >/dev/null 2>&1 &&
     curl --silent --fail "$URL/api/health" >/dev/null 2>&1; then
    CADDY_READY=1
    READY=1
    break
  fi

  for pid in "${PIDS[@]}"; do
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "A development server exited during startup. Recent logs:" >&2
      for log in dev_backend.log dev_frontend.log dev_caddy.log; do
        echo "--- $LOG_DIR/$log" >&2
        tail -n 30 "$LOG_DIR/$log" 2>/dev/null || true
      done
      exit 1
    fi
  done
  sleep 1
done

if [[ "$READY" -ne 1 ]]; then
  echo "Development servers did not become ready. Service checks:" >&2
  echo "FastAPI: $BACKEND_READY ($BACKEND_URL)" >&2
  echo "Vite:    $FRONTEND_READY ($FRONTEND_URL)" >&2
  echo "Caddy:   $CADDY_READY ($URL)" >&2
  for log in dev_backend.log dev_frontend.log dev_caddy.log; do
    echo "--- $LOG_DIR/$log" >&2
    tail -n 30 "$LOG_DIR/$log" 2>/dev/null || true
  done
  exit 1
fi

printf 'Active Learning Workbench: %s\n' "$URL"
printf 'FastAPI:  %s (proxied under /api)\n' "$BACKEND_URL"
printf 'Vite:     %s (proxied as the frontend)\n' "$FRONTEND_URL"
printf 'Press Ctrl+C to stop all three development servers.\n'

if command -v xdg-open >/dev/null 2>&1; then
  xdg-open "$URL" >/dev/null 2>&1 &
elif command -v open >/dev/null 2>&1; then
  open "$URL" >/dev/null 2>&1 &
fi

while kill -0 "${PIDS[0]}" 2>/dev/null &&
      kill -0 "${PIDS[1]}" 2>/dev/null &&
      kill -0 "${PIDS[2]}" 2>/dev/null; do
  sleep 2
done

echo "A development server exited; stopping the remaining processes." >&2
exit 1

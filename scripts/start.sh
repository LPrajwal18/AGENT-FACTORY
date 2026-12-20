#!/usr/bin/env bash
# One command to run Agent Factory: installs what is missing, rebuilds the UI when its sources changed, then serves
# the API, the UI and the scheduler (it runs inside the API process) on one origin, 0.0.0.0:${PORT:-8790}.
#   scripts/start.sh          production UI served by the API
#   scripts/start.sh --dev    also the Vite dev server with hot reload on :5173 (proxies /api to the API)
set -euo pipefail
cd "$(dirname "$0")/.."
[ -d "$HOME/.local/node/bin" ] && export PATH="$HOME/.local/node/bin:$PATH"
# Demo checkout has no .local of its own; keep using the owner's saved provider settings.
if [ -z "${AGENT_FACTORY_LOCAL_DIR:-}" ] && [ ! -f .local/settings.json ] && [ -f /home/prajwal/src/AGENT-FACTORY/.local/settings.json ]; then
  export AGENT_FACTORY_LOCAL_DIR=/home/prajwal/src/AGENT-FACTORY/.local
fi

if [ ! -x .venv/bin/uvicorn ] || [ ! -d frontend/node_modules ]; then
  echo "First run: installing (Python venv + UI dependencies)…"
  scripts/setup.sh --deps-only
fi
if [ ! -f frontend/dist/index.html ] ||
   [ -n "$(find frontend/src frontend/index.html frontend/vite.config.js -newer frontend/dist/index.html -print -quit)" ]; then
  echo "Building the UI…"
  (cd frontend && npm run build --silent)
fi

port="${PORT:-8790}"
ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
pids=()
trap 'kill "${pids[@]}" 2>/dev/null || true' EXIT INT TERM

if [ "${1:-}" = "--dev" ]; then
  (cd frontend && exec npm run dev --silent) &
  pids+=($!)
fi
HOST="${HOST:-0.0.0.0}" PORT="$port" scripts/run.sh &
pids+=($!)

for _ in $(seq 60); do curl -sf "http://127.0.0.1:$port/api/health" >/dev/null && break; sleep 0.5; done
echo
echo "Agent Factory is running (API + UI + scheduler). Ctrl+C stops it."
echo "  Open:          http://localhost:$port"
[ -n "$ip" ] && echo "  WSL IP / LAN:  http://$ip:$port"
[ "${1:-}" = "--dev" ] && echo "  Dev UI (HMR):  http://localhost:5173"
echo "  Real-model smoke test: .venv/bin/python scripts/real_smoke.py"
wait -n "${pids[@]}"

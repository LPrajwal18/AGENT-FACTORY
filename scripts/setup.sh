#!/usr/bin/env bash
# One-time setup: Python venv for the API, npm deps + production build for the UI.
set -euo pipefail
cd "$(dirname "$0")/.."

[ -d "$HOME/.local/node/bin" ] && export PATH="$HOME/.local/node/bin:$PATH"
command -v node >/dev/null || { echo "Node 20+ is required (https://nodejs.org)"; exit 1; }

python3 -m venv .venv
.venv/bin/pip install -q torch --index-url https://download.pytorch.org/whl/cpu
.venv/bin/pip install -q -e ".[dev,tools,memory]"
scripts/browser-setup.sh
grep -qi microsoft /proc/version && command -v py.exe >/dev/null && scripts/desktop-setup.sh

(cd frontend && npm install --no-audit --no-fund)
[ "${1:-}" = "--deps-only" ] && exit 0
(cd frontend && npm run build)
echo "Setup done. Start with: scripts/run.sh"

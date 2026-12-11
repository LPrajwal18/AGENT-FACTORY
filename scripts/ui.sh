#!/usr/bin/env bash
# Run an npm script in frontend/ (e.g. scripts/ui.sh build, scripts/ui.sh dev).
set -euo pipefail
cd "$(dirname "$0")/../frontend"
[ -d "$HOME/.local/node/bin" ] && export PATH="$HOME/.local/node/bin:$PATH"
exec npm run "${1:-build}"

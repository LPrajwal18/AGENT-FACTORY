#!/usr/bin/env bash
# Golden-path demo (brief, approve, run, critic, eval, deploy, schedule): scripted FakeProvider first, then the real
# model from Settings when a key is saved (hard token cap, `--cap N`). State goes to a temp dir, never .local/.
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/python scripts/demo.py
.venv/bin/python scripts/demo.py --real "$@"

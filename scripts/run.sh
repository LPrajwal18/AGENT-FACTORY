#!/usr/bin/env bash
# Serve the API and the built UI on one port (default 0.0.0.0:8790).
set -euo pipefail
cd "$(dirname "$0")/.."
exec .venv/bin/uvicorn agent_factory.api.main:app --app-dir backend --host "${HOST:-0.0.0.0}" --port "${PORT:-8790}"

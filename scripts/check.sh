#!/usr/bin/env bash
# Print the HTTP status of the main routes of a running server.
base="${1:-http://127.0.0.1:8790}"
for p in / /api/health /api/session /api/settings /api/providers; do
  echo "$(curl -s -o /dev/null -w '%{http_code}' "$base$p") $p"
done

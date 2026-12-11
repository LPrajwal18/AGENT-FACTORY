#!/usr/bin/env bash
# Install Playwright's Chromium plus, without sudo, the system libraries it needs (unpacked next to the browsers).
# With sudo available, `.venv/bin/playwright install-deps chromium` does the same system-wide.
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/playwright install chromium
libs="${PLAYWRIGHT_BROWSERS_PATH:-$HOME/.cache/ms-playwright}/libs"
missing=$(ldd "$(ls -d "${libs%/libs}"/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell | tail -1)" | grep -c 'not found' || true)
[ "$missing" = 0 ] && { echo "Chromium has all its libraries"; exit 0; }
tmp=$(mktemp -d)
(cd "$tmp" && apt-get download libnspr4 libnss3 "$(apt-cache show libasound2t64 >/dev/null 2>&1 && echo libasound2t64 || echo libasound2)")
mkdir -p "$libs"
for deb in "$tmp"/*.deb; do dpkg -x "$deb" "$tmp/root"; done
cp -a "$tmp"/root/usr/lib/x86_64-linux-gnu/. "$libs"/
rm -rf "$tmp"
echo "Chromium libraries unpacked into $libs"

#!/usr/bin/env bash
# Offline tests: no Cardputer, Bluetooth or Claude Code session needed.
# With uv, also checks that the committed .mpy files match their sources.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export PYTHONDONTWRITEBYTECODE=1
python3 -m unittest discover -s tests

if command -v uv >/dev/null 2>&1; then
  tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' EXIT
  uv run -q skills/cardputer-apps/scripts/build_mpy.py --bundle --out-dir "$tmp" >/dev/null
  for f in "$tmp"/*.mpy; do
    cmp "$f" "skills/cardputer-setup/device/$(basename "$f")" || {
      echo "stale: run  uv run skills/cardputer-apps/scripts/build_mpy.py --bundle" >&2; exit 1; }
  done
  echo "OK: precompiled modules match their sources"
else
  echo "SKIP: precompiled modules not checked (uv not found)"
fi

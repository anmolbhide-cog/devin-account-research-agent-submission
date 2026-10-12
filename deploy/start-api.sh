#!/usr/bin/env bash
# Starts the ARA API on a host with one persistent disk (Render: ARA_DATA_DIR=/var/data).
# What the API writes at runtime (the SQLite store in out/, the HTTP cache in .cache/, rep networks and voice in
# context/reps/, the watchlist in context/watchlist/, screener runs in context/screener/, tracked companies in
# context/tracker/) is moved onto the disk and symlinked back, so a redeploy
# keeps it. The first boot seeds the disk from the committed copies; later boots never overwrite what is there.
set -euo pipefail
cd "$(dirname "$0")/.."
DATA="${ARA_DATA_DIR:-}"
if [ -n "$DATA" ]; then
  mkdir -p "$DATA"
  for rel in out .cache context/reps context/watchlist context/outreach context/screener context/tracker web/public/faces web/public/logos fixtures/live; do
    dest="$DATA/$(echo "$rel" | tr '/' '_')"
    if [ ! -L "$rel" ]; then
      mkdir -p "$dest"
      if [ -d "$rel" ]; then cp -Rn "$rel/." "$dest/" 2>/dev/null || true; rm -rf "$rel"; fi
      mkdir -p "$(dirname "$rel")"
      ln -s "$dest" "$rel"
    fi
  done
fi
exec uvicorn ara.api:app --host 0.0.0.0 --port "${PORT:-8787}" --proxy-headers

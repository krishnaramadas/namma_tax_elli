#!/usr/bin/env bash
set -e

# On ephemeral hosts (Render, HF Spaces, etc.), auto-publish real data from budget/ on boot
if [ ! -f "data/published/works.csv" ] && [ -d "budget" ]; then
  echo "[BOOT] Publishing real data from budget/ into data/published/..."
  python -m ingest.publish_local_real_data
fi

exec uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}"

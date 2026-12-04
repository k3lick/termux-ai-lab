#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$ROOT/.termux-ai-lab.pid"

if [ ! -f "$PID_FILE" ]; then
  echo "No PID file found ($PID_FILE). Server may not be running."
  # best-effort fallback
  pkill -f "python3 .*server.py" 2>/dev/null && echo "Stopped matching server.py process." || true
  exit 0
fi

PID="$(cat "$PID_FILE" 2>/dev/null || true)"
if [ -z "$PID" ]; then
  echo "PID file was empty."
  rm -f "$PID_FILE"
  exit 0
fi

if kill -0 "$PID" 2>/dev/null; then
  echo "Stopping termux-ai-lab (PID $PID)..."
  kill "$PID" 2>/dev/null || true
  for _ in 1 2 3 4 5; do
    if ! kill -0 "$PID" 2>/dev/null; then
      break
    fi
    sleep 1
  done
  if kill -0 "$PID" 2>/dev/null; then
    echo "Force stopping PID $PID..."
    kill -9 "$PID" 2>/dev/null || true
  fi
  echo "Stopped."
else
  echo "Process $PID is not running."
fi

rm -f "$PID_FILE"

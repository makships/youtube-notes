#!/bin/bash
# Launch the youtube-notes local UI at http://localhost:8080
# Usage: ./launch-ui.sh

set -e
cd "$(dirname "$0")"

# Load Fuel iX helpers (sets FUELIX_API_KEY) — needed when launched outside an interactive shell
FUELIX_SH="$HOME/My Projects/_reference/fuelix/fuelix.sh"
if [ -f "$FUELIX_SH" ]; then
  source "$FUELIX_SH"
fi

if [ -z "$FUELIX_API_KEY" ]; then
  echo "Warning: FUELIX_API_KEY is not set. Note generation will fail without it."
fi

echo "Starting youtube-notes UI → http://localhost:8080"
# Open browser once the server is accepting connections
(until curl -s http://127.0.0.1:8080 >/dev/null 2>&1; do sleep 0.3; done; open http://localhost:8080) &
.venv/bin/uvicorn scripts.server:app --host 127.0.0.1 --port 8080

#!/usr/bin/env bash
set -euo pipefail

# Web control panel is the only process started automatically.
# Signal and training workers are started only by authenticated user actions.
: "${PORT:=8000}"
exec uvicorn control_api:app --host 0.0.0.0 --port "$PORT"

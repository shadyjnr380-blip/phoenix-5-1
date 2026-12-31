#!/usr/bin/env bash
set -euo pipefail
mkdir -p data models reports
# Train from freshly downloaded market history only when model artefacts are absent.
missing=0
for pair in EURUSD GBPUSD AUDUSD NZDUSD USDCAD USDCHF USDJPY; do
  [[ -s "models/${pair}.json" ]] || missing=1
done
if [[ "$missing" -eq 1 ]]; then
  python phoenix5.py train
fi
exec python phoenix5.py paper

#!/usr/bin/env bash
set -euo pipefail
mkdir -p data models reports

missing=0
for pair in EURUSD GBPUSD AUDUSD NZDUSD USDCAD USDCHF USDJPY; do
  [[ -s "models/${pair}.json" ]] || missing=1
done
if [[ "$missing" -eq 1 ]]; then
  # Training now exits non-zero if any configured pair fails.
  python phoenix5.py train
fi

python - <<'CHECK'
import json
from pathlib import Path
from phoenix.model import LogisticModel
cfg=json.loads(Path("config.json").read_text())
for pair in cfg["pairs"]:
    path=Path("models")/f"{pair}.json"
    if not path.is_file():
        raise SystemExit(f"STARTUP BLOCKED: missing model for {pair}")
    try:
        LogisticModel.load(path)
    except Exception as e:
        raise SystemExit(f"STARTUP BLOCKED: invalid model for {pair}: {e}")
print("All configured models passed validation.")
CHECK

exec python phoenix5.py paper

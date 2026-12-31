#!/usr/bin/env bash
set -euo pipefail
mkdir -p data models reports

python - <<'CHECK'
import json
import subprocess
import sys
from pathlib import Path
from phoenix.model import LogisticModel

cfg = json.loads(Path("config.json").read_text())
pairs = cfg["pairs"]
missing = [
    pair for pair in pairs
    if not (Path("models") / f"{pair}.json").is_file()
]

if missing:
    print("Training missing models:", ", ".join(missing))
    subprocess.run([sys.executable, "phoenix5.py", "train"], check=True)

for pair in pairs:
    path = Path("models") / f"{pair}.json"
    if not path.is_file():
        raise SystemExit(f"STARTUP BLOCKED: missing model for {pair}")
    try:
        LogisticModel.load(path)
    except Exception as exc:
        raise SystemExit(f"STARTUP BLOCKED: invalid model for {pair}: {exc}")

print("All configured models passed validation.")
CHECK

exec python phoenix5.py paper

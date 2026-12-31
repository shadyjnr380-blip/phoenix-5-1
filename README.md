# PHOENIX 5.1 — FX Research & Paper-Trading Engine

Python research engine for seven major FX pairs. The Railway worker is configured for **paper alerts only**; it does not connect to a broker or submit orders.

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python phoenix5.py train
python phoenix5.py backtest --cached
python phoenix5.py paper
```

`train` downloads historical M1 data from Dukascopy and writes model artefacts to `models/`. `paper` refreshes market data and writes alert-only records to `reports/paper_signals.csv`.

## Railway

The Dockerfile and `railway.json` start `start.sh`. On first boot it trains missing models from Dukascopy data, then runs the paper-alert loop. For persistent trained models, add a Railway volume mounted at `/app/models` (do not mount it at `/app`, which would hide the application code). The market-data cache and paper-signal journal are otherwise ephemeral and may be regenerated after restarts. Expect initial training and data downloads to take time.

## Important limitations

- `config.json` contains conservative provisional operating settings, not recovered original settings.
- The ZIP did not include the VIN source modules or trained model artefacts. VIN reports are retained as historical reports only; they are not executable model code.
- Backtest and paper signals are research outputs, not evidence of profitability. Validate with fresh out-of-sample data, realistic spreads/slippage, and independent review before considering live trading.
- No broker credentials, live-order adapter, or real-money execution are included.

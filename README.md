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

## PHOENIX 5.1 web control panel (development branch)

The mobile-friendly control panel is served by the same Railway application:
- Dashboard: `/`
- API status: `/api/status` (requires a bearer access token)
- API actions: `/api/signals/start`, `/api/signals/stop`, `/api/training/start`, `/api/training/stop`

Set a strong `PHOENIX_CONTROL_TOKEN` environment variable before exposing the dashboard. The browser asks for this token and keeps it only for the current tab session. Do not commit the token to GitHub.

**Safety state:** this development build does not auto-start signals or training. The API fails closed until the verified Pocket Option OTC cloud-feed adapter, Telegram delivery check, and OTC-only candidate-training adapter are implemented. It must not substitute Dukascopy or another provider for Pocket Option OTC prices. Training candidates must remain separate from the active model until out-of-sample validation passes.

Start locally with `uvicorn control_api:app --host 127.0.0.1 --port 8000`.

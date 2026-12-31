# PHOENIX 2.0 — research-first FX engine

This is an isolated v2 package. It does not overwrite PHOENIX 5.1.

## What changed
- Separate BUY and SELL binary models; SELL probability is not `1 - BUY`.
- Directional barrier outcomes: entry on the next M15 open, 1.25 ATR stop, 2 ATR target, 32 M15-bar horizon.
- Conservative stop-first handling when stop and target are both touched in one candle; unresolved/time-expired setups count as failures.
- Strict complete M15/H1/H4 candle construction from M1 data.
- Chronological 60/20/20 train/validation/untouched-test split with label-horizon purging.
- Probability calibration and thresholds are learned on validation only; final test is not used for selection.
- Reports win-rate confidence intervals, expectancy in R, profit factor and drawdown.
- Paper mode is alert-only. It never submits broker orders.

## Install / run in Termux
From the repository root:
```bash
python -m pip install -r requirements.txt
python phoenix2.py research --pairs EURUSD USDCAD
python phoenix2.py paper --pairs EURUSD USDCAD
```

`research` uses the existing `data/EURUSD_M1.csv` and `data/USDCAD_M1.csv` caches. It writes v2 models and reports under `models_v2/` and `reports_v2/`. It does not modify v1 models or reports.

`paper` reads the local cache and blocks signals if the latest feature candle is stale. It writes paper alerts only. It does not fetch live quotes itself; connect a reliable live bid/ask feed before interpreting it as a live-data test.

## Important limits
- Current user data is about six months and GBPUSD is absent. This is not enough to claim stable performance across market regimes.
- The backtest uses configured spread plus a slippage allowance, not tick-level historical bid/ask execution. It is a conservative research approximation, not a broker fill simulator.
- A 95% or 99% win rate is not guaranteed. The report's observed test win rate and Wilson 95% interval must be reviewed together with trade count, expectancy, costs and drawdown.
- Do not use real money based on this build. Demo-test first, and reject the model if untouched test expectancy is not positive after costs or the sample is too small.

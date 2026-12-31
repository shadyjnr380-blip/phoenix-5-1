# PHOENIX 3 Research Engine

Independent prediction research engine. It does not place orders and does not replace PHOENIX 5.1/2.0 or the production Telegram bot.

## Pocket Option OTC training (preferred target)

PHOENIX has a separate OTC-only pipeline. It supports:
- Historical Pocket Option OTC candles through OTCharts' read-only API.
- Licensed Pocket Option OTC CSV files, including Verihold-style `time_utc,open,high,low,close` files.
- No fake volume: OTC OHLC-only feeds are handled without inventing exchange volume.
- UTC+2 Pocket Option timestamps are normalized to UTC.
- Missing-candle gaps are excluded from directional labels so a one-minute expiry never jumps over a missing bar.
- A separate OTC model directory and report; OTC and ordinary FX models are never mixed.

### Train from Pocket Option OTC API

Install `otcharts` and set `OTCHARTS_API_KEY` as an environment variable (never commit the key). Then:

```bash
pip install -r phoenix3/requirements-otc.txt
python -m phoenix3.train_otc --days 365 --timeframe 60 --payout 0.80
```

The default watchlist is EURUSD_otc, GBPUSD_otc, USDJPY_otc, AUDUSD_otc and USDCAD_otc; symbols are checked against the live OTC catalogue before download.

**History access:** the free OTCharts key is only a small trial and does not include paging into older history. Multi-month historical training requires an eligible paid history plan (Build or higher). Current plan/quotas must be checked with the provider before subscribing. OTCharts is an independent data provider, not Pocket Option's official API, and it is read-only.

### Train from an OTC CSV

```bash
python -m phoenix3.train_otc --csv data_otc/EURUSD_otc_60s.csv --payout 0.80
```

CSV must contain a UTC `time_utc` or `timestamp` column and OHLC. Volume is optional. Only use datasets whose licence permits the intended use.

## Ordinary FX research (separate and not an OTC substitute)

```bash
pip install -r phoenix3/requirements.txt dukascopy-python
python -m phoenix3.train_duka --pairs EURUSD GBPUSD USDJPY USDCAD --days 365
```

These models are tagged `DUKASCOPY_BID — NOT POCKET OPTION OTC` and must never be presented as OTC-trained.

## Engine design

- BUY / SELL / WAIT three-class probabilities.
- Logistic regression, ExtraTrees and histogram gradient boosting ensemble.
- Calibration on a dedicated chronological segment.
- Purged train / calibration / selection / untouched forward-test partitions.
- Payout-aware thresholds and confidence intervals.
- Features include EMA/RSI/ATR/breakouts and independently implemented MACD, CCI, Awesome Oscillator and Parabolic SAR candidates.
- Learning journal, drift monitoring and gated model promotion are separate from live prediction.

All results are feed-specific. No model can promise 99% accuracy or guaranteed profits. The final test period is never used to tune thresholds or select models.

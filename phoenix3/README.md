# PHOENIX 3 Research Engine

Independent research engine; it does not replace PHOENIX 5.1/2.0 and never places orders.

## Design
- Causal M15 features from completed OHLCV candles only.
- Fixed-expiry directional labels with a neutral/no-trade class.
- Purged chronological train / calibration / selection / untouched-test partitions.
- Logistic and histogram-gradient-boosting models; validation-only ensemble weighting and probability calibration.
- Threshold selection accounts for the configured binary payout and a conservative confidence-bound gate.
- Reports coverage, accuracy, per-side precision, Brier score, log loss, Wilson intervals, and payout-adjusted expectancy.
- WAIT is the default when evidence is insufficient, data is stale, or the expected edge does not clear costs/payout.

## Data contract
Input CSV: `timestamp,open,high,low,close,volume`. Timestamps must be UTC or timezone-aware and strictly increasing. Use the exact price feed intended for eventual operation. Ordinary Dukascopy/FX candles are NOT Pocket Option OTC quotes and cannot validate OTC signals.

## Run
```bash
pip install -r phoenix3/requirements.txt
python -m phoenix3.cli research --csv data/EURUSD_M1.csv --pair EURUSD --expiry-bars 1 --payout 0.80
```

A one-bar expiry means one completed M15 candle. Train only with sufficient history. Results are research evidence, not a guarantee. Do not tune against the final test period.

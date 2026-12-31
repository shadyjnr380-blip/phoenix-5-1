# PHOENIX 3 — continuous learning plan

## Always-on loop (once a verified live feed is connected)
1. Validate feed identity, timestamps, completed-candle status, gaps, duplicates and stale data.
2. Build causal features only from completed candles.
3. Save each forecast, probabilities, model version, feed identity, candle time and expiry in the SQLite learning journal.
4. At expiry, resolve the forecast against the same feed and exact expiry convention. Never mix OTC and ordinary FX outcomes.
5. Track rolling accuracy, coverage, Brier score, log loss and payout-adjusted expectancy by pair, expiry, regime and model version.
6. Monitor feature and outcome drift. Drift triggers an alert and shadow research, not automatic strategy changes.
7. Train challenger candidates on expanding historical data. Calibrate and select on separate chronological windows with purging.
8. Compare challenger with current champion on a later untouched forward period.
9. Promote only if sample size and confidence-bound, calibration and payout-adjusted expectancy gates all pass. Require explicit operator approval.
10. Keep rollback-ready champion versions and complete audit history.

## Online/offline behavior
The analysis service must run on an always-on server/worker, not the user's phone. The phone can be offline while the server continues to collect data and journal forecasts. When the phone reconnects, it receives stored summaries and alerts. If the server/feed is unavailable, PHOENIX must mark data stale and issue WAIT.

## Strict boundaries
- No learning from unverified or synthetic outcomes.
- No updating model weights from a single win/loss.
- No leakage from future candles, overlapping label horizons or repeated tuning on the final test.
- No silent model promotion.
- No broker order execution in this research engine.
- Dukascopy FX history cannot establish Pocket Option OTC performance. A separate, legally and technically reliable OTC feed is required before OTC-specific learning can begin.

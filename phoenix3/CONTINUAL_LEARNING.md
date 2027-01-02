# PHOENIX 3 — continuous learning plan

## Always-on loop (iTick worker)

The iTick worker runs on the always-on server, not the phone. It backfills the configured history, collects new M1 bars, derives complete M15 candles, and by default trains an isolated research candidate at startup and every six hours. Candidate artifacts are stored under `/data/phoenix3_candidates/<UTC timestamp>/`. The active inference directory is never a training output target. A failed candidate run leaves the current model artifacts untouched.

Candidate retraining is a fresh chronological research run over the accumulated feed-specific archive; it is not an online weight update after every tick or candle. New data only becomes usable for supervised learning after its scheduled outcome horizon is available. Training cadence can be changed with `PHOENIX_RETRAIN_INTERVAL_SECONDS` (minimum one hour).

## Always-on learning loop (once a verified live feed is connected)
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
The analysis service runs on the always-on server, not the user's phone. The phone can be offline while the server continues to collect data and journal forecasts. When the phone reconnects, it receives stored summaries and alerts.

The Pocket Option OTC training worker starts independently of Telegram and does not pause simply because the live feed is disconnected. It reads the verified OTC candles already persisted on the server volume and performs historical archive reviews while the feed is stale or offline. When enough matching M1 execution history and M15 history are available, it runs the same OTC-only chronological candidate research against that archive. Research runs at startup and on a six-hour cadence by default; configure `PHOENIX_OTC_RESEARCH_INTERVAL_SECONDS` (minimum one hour) to change it.

If only M15 archive candles exist, PHOENIX still produces an archive-pattern review and flags that the exact +60-second entry / +15-minute expiry cannot be validated without M1 execution candles. Historical prices are never represented as live prices, and no historical-only review creates a current BUY/SELL signal. Live predictions remain fail-closed until the fresh authenticated Pocket Option feed and validated champion are available.

## Strict boundaries
- No learning from unverified or synthetic outcomes.
- No updating model weights from a single win/loss.
- No leakage from future candles, overlapping label horizons or repeated tuning on the final test.
- No silent model promotion.
- No broker order execution in this research engine.
- Dukascopy FX history cannot establish Pocket Option OTC performance. A separate, legally and technically reliable OTC feed is required before OTC-specific learning can begin.

## Independent public historical research archive

The OneBrain system uses a separate, always-on PHOENIX Historical Archive worker service connected to the gateway over a private authenticated Railway network. The worker has its own persistent volume and SQLite database at `/data/phoenix3_external_fx_history.sqlite3`; it is independent of Telegram, the Pocket Bridge app being open, and the gateway's small journal volume. It resumes monthly M15 downloads starting at `PHOENIX_EXTERNAL_HISTORY_START` (default `2020-01-01`). The initial instrument set is EURUSD, GBPUSD, USDJPY, AUDUSD, USDCAD, USDCHF, NZDUSD, EURJPY, GBPJPY and EURGBP. It advances one bounded month per request, uses a conservative request pause, retains completed chunks across restarts, and refreshes recent history at most daily after catching up.

For each instrument it produces descriptive candlestick and market-structure research, including doji/engulfing counts, next-M15-bar conditional direction observations, candle shape, relative volatility and directional efficiency. Once at least 600 usable bars exist, it also trains a separate research-only logistic-regression model using causal candle features, chronological train/validation/locked-test partitions and purged boundaries. It saves the per-pair research artifact on the worker's persistent volume and exposes the metrics and report to OneBrain through the private API and `/api/learning/report`. This lets OneBrain continue studying and testing a broad historical reference archive even when the Pocket Bridge is disconnected.

**Strict provenance boundary:** this archive is Dukascopy BID reference history, not Pocket Option OTC or the user's selected bridge feed. Its pattern studies and separate historical models are research-only and cannot create current BUY/SELL signals, settle OTC forecasts, contribute to OTC win-rate claims, or authorize model promotion. A good-looking historical score is not evidence of a Pocket Option OTC edge. OTC-specific research continues to require matching authenticated Pocket Option OTC data, including M1 execution history for the scheduled entry/expiry. The archive worker is independent of Telegram and Android foreground state.

Configuration:
- `PHOENIX_EXTERNAL_HISTORY_DB` — persistent archive database path (default under `/data`).
- `PHOENIX_EXTERNAL_HISTORY_START` — first UTC date to backfill (default `2020-01-01`).
- `PHOENIX_EXTERNAL_HISTORY_REQUEST_PAUSE` — minimum seconds between provider requests (default 15).
- `PHOENIX_EXTERNAL_HISTORY_RETRY_SECONDS` — retry delay after provider errors (default 300).
- `PHOENIX_EXTERNAL_HISTORY_RESEARCH_INTERVAL_SECONDS` — re-review and retrain from the saved archive while no fresh bars arrive (default 21600 seconds / six hours; minimum one hour).
- `PHOENIX_EXTERNAL_HISTORY_MODEL_DIR` — persistent directory for the separate per-pair historical research model artifacts (default under `/data`).

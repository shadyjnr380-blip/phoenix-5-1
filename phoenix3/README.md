# PHOENIX 4.0 Pro — ordinary-FX research brain

PHOENIX 3 is an isolated research engine for EUR/USD and GBP/USD, using standard non-OTC FX data. Each pair is researched independently. It does not place orders and does not replace PHOENIX 5.1/2.0 or the production Telegram bot.

## Safety and scope

- EUR/USD, GBP/USD and USD/JPY; BUY / SELL / WAIT (displayed as NO SIGNAL when no directional threshold is met).
- Fixed 15-minute expiry using M15 candles.
- Standard FX pairs only; OTC symbols and OTC data are excluded.
- Demo/paper testing only; no live order execution.
- No martingale, stake doubling, or automatic stake escalation.
- Never claim a win rate or profitability unless the exact test has been run and recorded.
- No credentials, cookies, API keys, or session tokens in source control.
- No model promotion without independent forward validation and explicit human approval.

## Ordinary-FX research data

The isolated research route can download standard FX BID candles from Dukascopy. This is not Pocket Option broker pricing and must not be presented as a substitute for the broker's execution feed. It is suitable for preliminary research only; any conclusions must be verified on the exact intended demo feed before practical use.

Example command (uses an explicit 50% research assumption, not a live broker payout quote):

```bash
pip install -r phoenix3/requirements.txt dukascopy-python
python -m phoenix3.train_duka --pairs EURUSD GBPUSD --days 730 --payout 0.80 --expiry-bars 1
```

## Research protocol

1. Audit candle timestamps, closed-candle handling, data gaps, and causal feature construction.
2. Define the exact schedule: signal after a completed M15 close, enter at the M1 open 60 seconds later, and settle at the M1 close exactly 15 minutes after entry. Purge two M15 bars at split boundaries; document ties and missing execution bars.
3. Keep the newest month locked. Use chronological walk-forward validation on earlier data.
4. Compare against a simple baseline and a frequency-matched random directional baseline.
5. Add one sourced candidate feature or filter at a time. Retain only if it beats the current baseline in at least three distinct periods.
6. Test WAIT filters, parameter sensitivity, and delayed entry.
7. Report trade count, accuracy, Wilson 95% interval, payout break-even, net stake-unit expectancy, and longest losing streak.
8. Log every paper signal before its outcome is known. Never promote automatically.

## Model design

The current research prototype contains logistic regression, ExtraTrees and histogram gradient boosting candidates; M15 trend/volatility/price-action features plus causal M1 intrabar microstructure features; and separate chronological partitions. M1 feature windows are shifted to bar-close timestamps and reject incomplete 15-minute windows, so no post-signal M1 data is used. Deterministic execution/label tests currently pass, but no trading-performance backtest has been run. Training defaults to a 50% research payout assumption, clearly identified as unverified. The always-on iTick worker periodically retrains isolated research candidates (startup plus every six hours by default); candidate artifacts are written under `/data/phoenix3_candidates/` and never overwrite the active inference directory. Candidate creation is not model promotion: a candidate must be independently reviewed and explicitly approved before any champion change. See `CONTINUAL_LEARNING.md` for the operating safeguards.

All results are feed-specific. No model can promise 100% accuracy or guaranteed profits.


## Feed-consistent paper-data collector

The Biquote collector stores EUR/USD and GBP/USD M15 closed bars and M1 execution bars independently under the feed identity BIQUOTE_MID_V1. It excludes the currently forming candle and bars marked as backfilled, because those may use a different price basis. It stores mid-price OHLC and tick counts in SQLite and uses bar-close timestamps for the research engine. Biquote's OHLC endpoint returns a rolling window only; date-range query parameters did not expand the historical window in live testing. The collector therefore only accumulates new candles while online, and cannot by itself meet the 1,500-row research minimum quickly. The existing Dukascopy-trained models are not compatible with this feed. Each pair needs at least 1,500 qualifying M15 rows, aligned M1 execution coverage, and a valid newest-month lockbox, followed by fresh feed-specific training and validation before predictions can be enabled.

Run a collection pass from an always-on worker:

    import asyncio
    from phoenix3.biquote_collector import BiquoteM15Collector

    collector = BiquoteM15Collector("/persistent/path/phoenix_biquote.sqlite3")
    print(asyncio.run(collector.collect_once()))

The collector is idempotent; repeated passes do not duplicate candles. The SQLite file must be on persistent storage. A free ephemeral web-service filesystem is not sufficient for continuous learning. The live OHLC response is a rolling window, not a long historical archive. Historical availability is not assumed: inspect database coverage before training. A feed-specific model must be trained and validated on this exact feed before it is used; Dukascopy BID models are rejected when the expected feed identity does not match.

    
The collector captures both M15 feature candles and M1 execution candles for the 60-second scheduled entry and 15-minute settlement. Use collector.load() for M15 features and collector.load_m1() for M1 execution prices. The worker can run collector.run_forever(interval_seconds=60) on an always-on host.

    
Run the collector worker as a long-running process with:

    PHOENIX_DB_PATH=/persistent/path/phoenix_biquote.sqlite3 python -m phoenix3.collect_biquote

The worker retries failed collection cycles and records their status in SQLite. Set PHOENIX_DB_PATH to a persistent mounted disk; the default local path is only for development.


## PHOENIX 4.0 Pro decision tiers

PHOENIX 4.0 keeps two separate decision paths:

- **QUALIFIED** preserves the conservative selection gate: minimum sample count, positive development expectancy, and a Wilson lower confidence bound above the supplied payout break-even. The locked month is never used to choose this gate.
- **FLEX** is an explicitly experimental opportunity tier. Its directional confidence cutoffs are derived only from the chronological selection partition using a target-side-coverage quantile. It does not claim profitability and does not weaken or overwrite QUALIFIED. It is reported separately in `flex_test` and `flex_decision`.

FLEX is designed to reduce excessive silence while retaining a directional-vs-neutral margin. It cannot guarantee one or two signals in every 20-minute window: markets may be flat, uncertain, closed, or missing valid candles. The engine evaluates completed M15 signal candles, so its native opportunity cadence remains tied to that timeframe. Do not manufacture entries to satisfy a frequency target.

The inference response exposes `qualified_signal`, `flex_signal`, and `recommended_signal`. Existing `signal` remains the QUALIFIED result for backward compatibility. FLEX must remain labelled experimental in any later user interface or bot integration.

Version 4.0 does not claim 100x runtime speed. Performance improvements must be benchmarked on the actual host and representative datasets before any speed multiplier is advertised.


## Automated research and deployment packaging

Every PHOENIX 3 workflow run validates the code, trains EURUSD and GBPUSD independently, then verifies both locked out-of-sample reports and model SHA-256 hashes. Only when both pair jobs succeed does the final job create `phoenix3-deployment-bundle.zip` with the two model sets, pair reports, OOS outputs, and a combined review. The bundle is a research/paper package only: Dukascopy BID data is not verified Pocket Option execution pricing, and packaging does not approve live trading. The workflow is registered on the repository default branch but only runs for pushes to `phoenix-3-research`.

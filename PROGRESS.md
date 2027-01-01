# PHOENIX progress log

Last updated: 2026-12-31

## Current scope
- Signals: BUY / SELL / WAIT only.
- Standard non-OTC FX pairs only.
- Demo/paper testing only; no live order execution.
- No martingale or stake doubling.
- Never claim a performance result unless the exact test was run and recorded.
- Never put API keys, passwords, cookies, or session tokens in GitHub.
- Read this file first at the start of every work session.

## Safe working area
- Repository: shadyjnr380-blip/phoenix-5-1
- Research branch: phoenix-3-research
- Draft PR: https://github.com/shadyjnr380-blip/phoenix-5-1/pull/2
- Current research branch head at this update: a72d6b6e031232daaabb35cf63e43bc46bf575cb
- Production PHOENIX 5.1/2.0 and the separate production Telegram bot have not been changed.
- PR remains draft; do not merge or deploy without explicit approval.

## Work completed in this session
1. Read this file before work and performed a static audit of the research engine and the separate production Telegram bot.
2. Removed the OTC downloader, OTC trainer, OTC dependency file, OTC tests, and OTC GitHub Actions workflow from the research branch. Updated the research README and PR description to standard FX only.
3. Fixed ordinary-FX trainer syntax.
4. Rebuilt labels around the required execution model: signal after a candle closes, enter at the next candle open, settle at the expiry candle close.
5. Kept raw trade returns separate from BUY/SELL/WAIT classification so trade wins/losses are calculated from the actual entry-to-expiry price direction. Exact ties are zero P/L; win-rate confidence intervals exclude ties; expectancy includes ties as zero P/L.
6. Removed fabricated volume when a source has no volume/tick-volume. M15 aggregation now preserves missing volume instead of converting it to artificial zeros.
7. Removed ensemble-weight tuning on the same calibration observations; current prototype uses equal model weights. Probability calibration remains a separate calibration step; signal thresholds are selected on the selection partition.
8. Added deterministic tests for next-open entry, expiry-close settlement, gap-crossing label rejection, feature no-repainting, tie/P&L accounting, losing streaks, and unavailable volume.

## Verified engineering checks
- PHOENIX 3 research workflow passed on commit a72d6b6e031232daaabb35cf63e43bc46bf575cb: 13 tests passed.
- Main repository PHOENIX checks also passed on that commit.
- These are code/unit-test results only. They are NOT a trading backtest and do not establish accuracy, profitability, or live readiness.

## Static audit notes on production Telegram bot
- The separate production bot uses a rule-based EMA/RSI/ADX score on Biquote 5-minute candles for EURUSD, GBPUSD and USDJPY.
- It ignores the currently forming candle, but does not provide calibrated probabilities or a verified outcome ledger.
- Its scan loop sleeps 300 seconds after a scan, so it is not guaranteed to align exactly with candle boundaries.
- The Render Free deployment cannot guarantee continuous 24/7 scanning.
- No production files, Render settings, bot credentials, or deployment were changed.

## Still not done / not verified
- No selected pair, expiry, or payout has been confirmed by the user.
- No performance backtest has been run.
- No newest-month lockbox or walk-forward performance test has been run.
- No random-signal comparison, parameter sensitivity test, or 3-second delayed-entry test has been run. The 3-second test requires tick/second-level quotes; M15 candles cannot support it.
- No Pocket Option demo-feed price alignment has been verified. Dukascopy BID data is standard FX research data, not Pocket Option execution prices.
- No 300-signal forward paper log exists.
- No live feed, automated learning loop, or production model promotion is claimed.

## Next steps
1. Obtain the user's exact non-OTC pairs, expiry, and payout before any performance backtest.
2. Confirm data source and timestamp convention. Dukascopy BID can be used for preliminary research, but results must not be presented as Pocket Option broker results.
3. Run the fixed next-open/expiry-close baseline and report signal count, wins/losses/ties, win rate, Wilson 95% lower bound, break-even rate, net stake-unit profit, expectancy, and longest losing streak.
4. Keep the newest month locked; walk-forward on earlier data only.
5. Compare against a simple baseline and frequency-matched random signals.
6. Add one sourced candidate feature/filter at a time; retain only if it beats baseline in at least three distinct periods.
7. Test WAIT filters, small parameter changes, and delayed entry only with data at sufficient resolution.
8. Evaluate the locked month once after all earlier checks pass.
9. Log every paper signal before its outcome is known. Review only after at least 300 matured signals; never promote automatically.

## Risk controls
- Paper/demo only.
- No martingale or stake escalation.
- No live order execution.
- No secrets in source control or chat.
- No automatic model promotion.
- No production merge or deployment without explicit approval.


## Calendar lockbox implementation update — 2026-12-31
- Replaced the percentage-based final test partition with a date-based lockbox: the newest calendar month is held out completely; earlier data is divided chronologically into train/calibration/selection blocks with the label horizon purged at each boundary and before the lockbox.
- Research reports now identify the held-out month explicitly as `locked_month`.
- Added a deterministic test proving the newest calendar month is absent from train/calibration/selection and is the only test partition.
- Latest PHOENIX 3 research workflow passed on code commit `b2bed58c3a5c530853d904948b7a8e7cb3c03f06`: 13 tests passed.
- Main repository PHOENIX checks passed on the same code commit.
- Still no performance backtest, no pair/expiry/payout confirmation, and no broker-feed validation. A passing unit-test suite is not a trading-performance result.


## Scope hardening — 2026-12-31
- Enforced the user's final scope in code: EUR/USD only and one M15 bar (15-minute expiry). The research engine, CLI, and Dukascopy trainer reject other pairs/expiry settings.
- Removed the trainer's implicit 80% payout. A payout must now be supplied explicitly; the GitHub training workflow is manual-only and requires the operator to enter the currently displayed EUR/USD net payout. This prevents an old assumed payout from silently driving threshold selection.
- Updated the training workflow to train EUR/USD only; removed the scheduled multi-pair training run.
- Added regression tests for pair and expiry restrictions.
- Important: Dukascopy BID remains research data, not Pocket Option execution pricing. The model is still NOT connected to the production Telegram bot. Production bot uses Biquote M5 data, so a feed/timeframe bridge cannot safely be enabled until equivalent, verified EUR/USD M15 data and timestamp conventions are established.
- No performance backtest was run in this commit. No model artifact is approved for production use. No production repository, deployment, bot credentials, or live trading path was changed.

    
## M15 feed-integrity hardening — 2026-12-31
- Added a strict 15-minute median-cadence guard to research labels, training, and latest inference, preventing M1/M5 inputs from being silently treated as M15.
- Added timezone, ordering, duplicate, and exact-minute-boundary validation before M1-to-M15 aggregation.
- Added regression tests for M5 input and misaligned M1 timestamps.
- Corrected a literal escaped newline in the README safety list.
- These are engineering safeguards only. No market-history performance backtest has been run, no model is approved for production, and production remains unchanged.

    
## Research-run simplification — 2026-12-31
- Removed the payout question from the manual GitHub training workflow. Training now uses a documented 50% research assumption by default and records that it is not a verified Pocket Option quote.
- The report continues to expose the payout assumption and corresponding break-even probability. This is not a claim about current broker payout.
- EUR/USD and 15-minute expiry remain fixed. Production bot remains untouched.

    
## Model integrity and provenance — 2026-12-31
- Added SHA-256 hashes for each trained model artifact and fail-closed verification before inference. A model file changed independently of its report is rejected.
- Added training-data date range, row count, partition sizes, class counts, and deterministic random seed to the research report.
- Bumped research artifact version to 3.2.0 and added tests for altered or missing model hashes.
- This strengthens reproducibility and prevents silent model/report mismatches; it does not establish predictive performance or connect the production bot.


## Benchmark evaluation upgrade — 2026-12-31
- Added a selection-tuned 8-bar momentum baseline using development/selection data only, then evaluated it on the untouched locked month.
- Added 1,000-run frequency- and direction-matched random-signal benchmarking on the locked month.
- Added payout sensitivity from 50% to 95% using the exact same locked-month signals and outcomes; no payout scenario changes signal selection.
- Added deterministic tests for baseline isolation, random reproducibility, and payout sensitivity.
- These are evaluation tools, not performance results. Actual results require a completed historical download and model run; no profitability claim is made.

    
## Calibration and regime diagnostics — 2026-12-31
- Added multiclass log loss, 10-bin expected calibration error, and confidence-bin counts/accuracy to locked-month metrics.
- Added low/medium/high realized-volatility regime metrics on the untouched test month.
- These diagnostics help expose overconfidence and regime concentration; they do not prove the model has an edge.


## Feed-consistent collection foundation — 2026-12-31
- Added a read-only EUR/USD M15 Biquote collector with UTC bar-close timestamps, closed-bar-only filtering, backfilled-bar exclusion, idempotent SQLite storage, and collection health records.
- Added parser/storage tests and explicit feed identity BIQUOTE_MID_V1.
- Inference now requires the caller to provide the expected feed identity; model/report/feed mismatches fail closed.
- The collector is not yet deployed or continuously running. The SQLite database must be hosted on persistent storage. Biquote M15 history is a rolling 192-bar window, so the collector must accumulate a long same-feed history before a credible Biquote-trained model can be validated.
- Biquote mid-price data is still not proven equal to Pocket Option executable prices. No live trading or production model connection is enabled.


## Collector reliability tests — 2026-12-31
- Made SQLite connection lifecycle explicit: commits/rollbacks are controlled and connections always close.
- Added tests for fresh-feed health status and explicit model/feed identity mismatch rejection.
- Collector data remains immutable/idempotent; invalid limits are rejected.


## Exact scheduled-entry label correction — 2026-12-31
- Replaced the research engine's trading labels with the requested execution schedule: signal after completed M15 close, entry at the M1 open 60 seconds later, and settlement at the M1 close exactly 15 minutes after entry.
- Missing M1 bars anywhere in the 15-minute execution window invalidate that sample; the model cannot fill missing prices or silently fall back to M15 open/close.
- Training now retains the source M1 execution candles and passes them separately from M15 feature candles.
- Walk-forward split purging was increased to two M15 bars to cover the 16-minute signal-to-settlement horizon.
- Added tests proving exact entry/expiry prices, missing-minute rejection, and fixed timing contract.
- This corrects a material mismatch in the earlier research-label convention. Previous M15 next-open label results, if any, must not be used as evidence for the 60-second scheduled-entry strategy.

    
## Dual-timeframe collection — 2026-12-31
- Extended the Biquote collector to persist both completed M15 feature candles and completed M1 execution candles with exact UTC timestamps and a shared feed identity.
- M15 bars are indexed at close time; M1 bars retain open time. This matches the 60-second entry and 15-minute settlement label contract.
- Added a continuous polling loop with health logging and retry-on-next-cycle behaviour, plus separate M15/M1 load methods.
- Added tests for M1 parser semantics, idempotent M1 storage, and joint M15/M1 collection.
- Collection is not deployed; it requires an always-on worker and persistent disk. Feed equivalence to Pocket Option remains unverified.


## Timestamp-grid validation — 2026-12-31
- Tightened M15 and M1 validation to require exact UTC minute-grid alignment, not just the correct median interval.
- Added M1 OHLC envelope checks so malformed execution prices are rejected before labelling.
- Added a regression test for off-grid timestamps.


## Collector worker entrypoint — 2026-12-31
- Added a runnable long-lived worker entrypoint (python -m phoenix3.collect_biquote) with environment-configurable persistent database path and collection interval.
- Collection failures are logged and retried on the next cycle while health records remain in SQLite.
- This worker has not been deployed or started on a persistent host.


## Model schedule compatibility guard — 2026-12-31
- Bumped the model artifact version to 3.3.0 after changing label semantics to exact 60-second scheduled entry and 15-minute M1 settlement.
- Inference now rejects older artifacts that do not declare the exact schedule, in addition to feed identity and SHA-256 checks.
- This prevents earlier next-M15-open models from being mistaken for models trained for the requested schedule.

## Verified historical baseline and next research cycle — 2026-12-31
- 730-day Dukascopy BID training completed. 46,863 valid rows; train 31,375, calibration 6,722, selection 6,724, locked December 2026 test 2,036.
- Locked-month ensemble argmax accuracy 51.4%; Brier 0.1705; log loss 0.7528; ECE 0.00565. Strict selection gate chose no BUY/SELL thresholds; 0% coverage. No trading edge demonstrated.
- Training artifacts were inspected directly; the ExtraTrees model's feature importance was diffuse, with time-of-day and volatility among the largest features. This is not evidence of a durable predictive edge.
- Next research run uses an 80% net-return assumption based only on the user's earlier $10 stake / $18 total-return example. This is not a verified current Pocket Option payout.
- New M1 microstructure features are now included: 5m/15m return, realized volatility, path efficiency, up-minute fraction, volatility ratio, range/ATR, close location, tick-volume z-score and availability flag. All features are aligned to completed M1 bar-close timestamps; incomplete windows are rejected.
- Latest research CI before this feature expansion passed 42 tests. The expanded suite and retraining must pass before the new model can be evaluated.


## PHOENIX 3 continuation — 2027-01-01

- Current research branch head verified: `c169c53731adf287f3f6bf7ea0c9a28fecd75056`.
- The PHOENIX 3 research checks and repository PHOENIX checks both completed successfully on this exact head. The research test suite passed; these are engineering checks, not evidence of improved trading accuracy.
- Added transparent human-style strategy proxy comparisons (trend following, mean reversion, breakout, liquidity-sweep reversal). These are not measurements of real human analysts.
- The two-pair historical research/training workflow run `53073738175` remains pending and currently has no jobs assigned. No new trained artifact or performance report was produced by that run.
- The 99% figure is an aspirational research target, not a demonstrated result or guarantee. Any future accuracy claim must state exact pair/feed, entry and expiry schedule, payout/cost assumptions, sample size, wins/losses/ties, coverage, Wilson interval, and expectancy.
- Next priority: unblock or replace the pending training/evaluation run, obtain fresh walk-forward and locked-month results for EURUSD and GBPUSD, then retain only changes that improve unseen-data results after realistic costs. Do not tune against the locked month.
- Research-only boundary remains in force: no merge, production deployment, Railway changes, automatic promotion, or live execution.


## 2027-01-01 — zero-coverage semantics, stale-alert test, and ledger audit

- Research branch at this entry: `4a2c252f9e479fa871fdd363b0a922e1014d6aa2`.
- Corrected `phoenix3.engine._metrics` and `phoenix3.validation.classification_report`: when a decision policy produces zero trades, accuracy, Wilson interval, and trade expectancy are now `null`/undefined rather than misleading 0%. Net profit remains zero and coverage remains 0%.
- Added regression tests for zero-signal metrics and for a scheduled Telegram alert received 2m45s after its scheduled entry. The research bot returns an empty message for that stale scheduled alert. This verifies the research code's suppression rule; it does not prove that the user's historical Telegram message originated from this isolated branch.
- Verified PHOENIX 3 research CI on commit `52cb8e38abe7ddc4bae1f25073ccfc8d9e462027`: 172 tests passed, 1 warning. The same 172-test suite passed again on `4a2c252f9e479fa871fdd363b0a922e1014d6aa2` (run 53094120164). Main repository checks also passed (run 53094120163). These are software checks, not trading-performance evidence.
- Audited the completed historical artifact from run 53008101246 (training commit `c7e21e460d790e77a612922535c34357c1d4225d`): EURUSD Dukascopy BID data contained 46,863 rows from 2025-01-02 10:00 UTC to 2026-12-31 17:00 UTC; the untouched December 2026 lockbox had 2,042 rows. This is standard BID research data, not verified Pocket Option execution pricing.
- EURUSD experimental flex policy on that lockbox: 1,117 signals (54.70% coverage), 596 wins / 512 losses / 9 ties; 53.79% accuracy excluding ties, Wilson 95% interval 50.85%–56.71%; expectancy −0.03151 stake units at the documented 80% net-payout research assumption. Brier 0.17065, log loss 0.75343, 10-bin ECE 0.01646. This policy was marked experimental and is not the qualified policy.
- EURUSD qualified policy emitted zero signals. Its accuracy and expectancy are not estimable; the prior report's 0.0 values were a reporting defect corrected by the current commit. The frequency-matched random baseline also matched zero qualified signals, so it cannot establish an edge for the experimental flex policy. No positive expectancy or predictive edge is established.
- Supabase project was ACTIVE_HEALTHY. Existing schema inspection found six PHOENIX ledger tables, all empty, with existing immutable UPDATE/DELETE triggers and an outcome schedule guard. Additive migrations `phoenix_ledger_append_only_v1` and `phoenix_remove_duplicate_append_only_guards` were applied; final verified grants for those tables are SELECT/INSERT for `service_role` only, with RLS enabled, no anon/authenticated grants, no public policies, and TRUNCATE/UPDATE/DELETE revoked from service_role. Existing immutable triggers were retained; duplicate triggers introduced by the first migration were removed in the follow-up migration. No rows were added.
- The supplied GBPUSD forecast cannot be outcome-verified: the Supabase prediction/candle ledger has zero rows, and Railway read access was refused for the connected viewer role. No exact iTick M1 entry-open/expiry-close prices were available. Do not infer a result from another feed.
- Historical training run 53093932192 passed its preflight validation, but its EURUSD and GBPUSD training jobs were still running at the last check; no new artifact/result is claimed from that run.
- Scope note: the existing research branch and the already-running historical workflow still include GBPUSD from prior branch work. This conflicts with the current EURUSD-only research instruction and must be reconciled before any future GBPUSD model use or promotion. Production remains unchanged; PR #2 remains draft and unmerged.


## 2027-01-01 — independent side validation and leakage-safe confidence policy

- Research branch head at this entry: `b2fe9acb665c94b8ed4b324aa4db965fdf844d64`.
- Added chronological confidence-calibration and threshold-selection separation: the confidence mapping is fit on an earlier policy slice; thresholds are chosen on a later slice with a two-row purge between them. This avoids fitting and evaluating the confidence mapping on the same observations.
- Added independent BUY and SELL empirical confidence calibrators. Each side receives its own threshold and locked-test validation; a failed BUY gate does not block an independently passing SELL gate.
- Inference resolution is now explicit: only BUY passes → BUY; only SELL passes → SELL; both pass → WAIT (conflict); neither passes → WAIT.
- Directional qualification requires at least 60% observed hit rate, at least 30 signals and decisive outcomes, a 95% Wilson lower bound above 50%, and positive payout-adjusted expectancy. Zero-signal metrics remain undefined rather than fabricated zeros.
- Added regression coverage for chronological purging, side-specific gate resolution, and the inference case where BUY fails while SELL passes.
- PHOENIX 3 research checks passed on this head: 194 tests passed, 1 expected numerical-overflow warning from an input-rejection test. Main PHOENIX checks also passed.
- Latest retraining workflow run `53102717722` is pending with no jobs assigned yet. No new model artifact or post-change trading-performance result is claimed. Production remains unchanged and the research branch remains unmerged.

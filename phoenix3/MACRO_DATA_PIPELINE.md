# PHOENIX 3 macro data acquisition and point-in-time contract

Status: research-only implementation. The point-in-time feature builder is now wired into the isolated research training and inference interfaces. No provider credentials are configured, no real macro archive has been ingested, and no live fundamental feed is active.

## Decision

Use a two-source design rather than pretending one free calendar is a complete historical macro dataset:

1. **Historical training/evaluation source:** a licensed point-in-time economic calendar that preserves the consensus snapshot available before each release, the actual value, the original scheduled/release timestamp, revisions, currency, indicator identity and impact. Trading Economics documents actual, survey consensus and point-in-time calendar history. Its published Standard API pricing is currently USD 199/month after the trial; do not subscribe automatically.
2. **Live event-risk source:** a separate current calendar feed can be used for upcoming-event proximity only after timestamp, impact and update freshness checks. ShowMyTrades publishes a no-key upcoming calendar API for major currencies, but its public description does not establish a point-in-time historical consensus archive. Treat it as a candidate live event feed, not a historical training source.

FRED/ALFRED can supplement US macro history and vintage/release-date research, but it is not a substitute for economist-survey consensus snapshots. Use official ECB, Federal Reserve and Bank of England sources for policy-rate observations where their timestamps and effective dates can be verified.

## Required canonical tables

### economic_releases

Required fields:
- `release_id`: stable provider event/release identifier
- `currency`: ISO currency code (EUR, USD, GBP)
- `indicator`: stable normalized indicator key, not display text alone
- `scheduled_at_utc`: timestamp known before release
- `released_at_utc`: actual publication timestamp, nullable until known
- `actual`: numeric actual, nullable until published
- `actual_available_at_utc`: historical first-seen timestamp when the actual became available to the market/provider; this is distinct from when PHOENIX later downloads the archive
- `consensus`: numeric consensus snapshot captured before publication
- `previous`: prior published value, nullable
- `importance`: normalized 1/2/3 impact
- `consensus_snapshot_at_utc`: when the consensus value was observed
- `retrieved_at_utc`: when PHOENIX obtained the record
- `revision_of`: prior release/version identifier, nullable
- `provider`, `raw_record_hash`: lineage and immutable raw-record identity

### policy_rates

Required fields:
- `currency`, `effective_at_utc`, `decision_at_utc`, `policy_rate`
- `retrieved_at_utc`, `provider`, `raw_record_hash`

### event_calendar_snapshots

Store each calendar snapshot, not only the latest event row:
- `event_id`, `currency`, `indicator`, `scheduled_at_utc`, `importance`
- `observed_at_utc`, `retrieved_at_utc`, `provider`, `raw_record_hash`

## Leakage and quality gates

- A consensus value is usable only if `consensus_snapshot_at_utc < released_at_utc` and the snapshot was available by the forecast decision time.
- Actual values become visible only at or after both `released_at_utc` and historical `actual_available_at_utc`; revised values must be separate versions with their own availability timestamps. Archive ingestion `retrieved_at_utc` is provenance only and must never be mistaken for historical market availability.
- Never backfill a historical event with today's consensus or revised actual and pretend it was known then.
- Store all timestamps in UTC and preserve original provider timestamps/time zones in raw records.
- Reject duplicate provider IDs with conflicting payload hashes; retain revisions explicitly.
- Do not infer missing release times from date-only values for 15-minute event windows.
- Require source freshness, currency coverage, event coverage and null-rate reports before enabling any live event-risk feature.
- Keep missing-data flags distinct for releases, consensus, rates and calendar coverage. Missing data is not a neutral surprise.
- Do not train or validate a macro model until coverage and point-in-time integrity can be demonstrated on the exact historical period used for the price outcomes.

## Research protocol

1. Build a 24-month EUR/USD and GBP/USD release archive, prioritizing central-bank decisions, CPI/inflation, employment/wages, GDP, PMIs and retail sales.
2. Reconstruct only information available at each M15 decision timestamp.
3. Compare technical-only, macro-only and combined models with chronological walk-forward folds, purge/embargo around overlapping labels, and an untouched locked test.
4. Evaluate directional accuracy, Brier/log loss, calibration, coverage, Wilson intervals and net expectancy at realistic payout, spread and slippage.
5. Test event-risk separately from direction. A high-impact event can justify WAIT or reduced confidence without implying BUY or SELL.
6. Keep all macro experiments on the research branch. No production integration or model promotion without explicit approval and unseen-data evidence.

## Current limitation

The feature builder in `fundamentals.py` now produces category-level inflation, labour, growth, central-bank and sentiment surprise features; currency-relative surprise impulses; 30/90-day surprise breadth and dispersion; standardized previous-release revisions; policy-rate differentials and 90/180-day policy momentum; and observed-calendar event density/proximity. The research engine accepts these features during training and requires the same archive inputs at inference for any macro-enabled model. `train_duka.py --macro-dir` loads normalized pair-specific CSV archives and enforces strict PIT timestamps. The Telegram research code looks for matching archives under `PHOENIX_MACRO_DATA_DIR` and skips a macro-enabled pair if none are present. No paid provider has been purchased or authorized. Do not fabricate historical consensus, release times, or a live feed.


## Implementation status (2027-01-01)

The research branch now includes `macro_research.py`:

- `audit_point_in_time_releases()` checks that a consensus snapshot predates the scheduled release and was timestamped as available by the forecast decision. Actuals require a historical first-seen timestamp no earlier than publication and no later than the decision. Later archive ingestion time is recorded as provenance only, never as historical market availability. It reports row-level validity masks and duplicate raw-hash counts.
- `compare_macro_ablation()` runs a simple, fixed logistic-regression benchmark across matched expanding chronological folds for technical-only, macro-only and combined features. It reports log loss, Brier score, directional accuracy and directional coverage. It is diagnostic only, does not tune or promote models, and is not a substitute for the full PHOENIX tournament or locked-test process.
- Tests cover temporal leakage rejection, provenance requirements, fold matching and index alignment.

### Provider candidates and limitations

- **Algovex:** its current public product page advertises a free key with 25 requests/day and 90 days of calendar/release data, plus point-in-time release history since 2015 on paid/expanded access. The page advertises actual, economist consensus, consensus source, first-seen timestamp and revision vintages. This is a promising candidate for a limited pilot, but the advertised free 90-day window is not sufficient for a multi-year locked historical backtest. No account or key has been created. See https://algovex.ai/data-api and https://algovex.ai/economic-calendar/api/.
- **ShowMyTrades:** its public calendar endpoint is no-key and covers upcoming USD/EUR/GBP and other major-currency events, with forecast/actual fields. Its documentation explicitly says the history starts only six hours in the past and snapshots must be collected prospectively. It is therefore suitable only as a candidate live event-risk feed after schema, freshness and licensing checks—not historical training data. See https://showmytrades.com/docs/api/economic-calendar.
- **Trading Economics:** documents point-in-time calendar queries preserving historical values as they appeared on a specified date. It remains a commercial historical-source option; no subscription has been authorized or purchased. See https://docs.tradingeconomics.com/economic_calendar/point-in-time/.

### Remaining blockers

No provider has been authenticated, licensed, or connected. No real release archive has been downloaded, so no macro-only or combined trading-performance result exists yet. Do not use the synthetic unit-test fixtures as evidence of predictive skill. Before any training experiment, ingest the provider's raw records with immutable hashes, run the PIT audit, quantify coverage by pair/currency/indicator/month, and reject the archive if consensus snapshots or actual publication timestamps cannot be verified. Keep the current live model, feature list and production inference untouched.


## Macro model training interface (research only)

Place normalized, provider-exported files in a directory using these names:
- `EURUSD_releases.csv` / `GBPUSD_releases.csv`: required fields `timestamp,currency,indicator,actual,consensus,released_at_utc,actual_available_at_utc,consensus_snapshot_at_utc,retrieved_at_utc`.
- `EURUSD_policy_rates.csv` / `GBPUSD_policy_rates.csv`: required fields `timestamp,currency,policy_rate,available_at_utc`.
- `EURUSD_calendar.csv` / `GBPUSD_calendar.csv`: required fields `timestamp,currency,importance,observed_at_utc`.

Run `python -m phoenix3.train_duka --pairs EURUSD GBPUSD --days 730 --macro-dir /path/to/pit_macro_archive`. The same chronological partitions, ensemble tournament and locked-test rules are used, with macro columns added to the model schema. Strict PIT validation rejects a release archive if consensus was not observed before publication, rejects rates without availability timestamps, and rejects calendar events without observation timestamps. No synthetic rows or current revised values may be backfilled into historical decisions.

The research model report records macro feature names, strict-PIT mode, archive SHA-256 hashes, PIT completeness and mean coverage. Inference requires matching pair-specific macro archives; it cannot silently substitute zero-valued features. A real macro model has **not yet been trained** because no licensed/verified point-in-time archive has been supplied or connected. Existing synthetic unit tests are engineering tests only, not performance evidence.


### Training archive admission checks

The research CLI refuses a fundamental training run unless all three pair-specific files are present. For each currency in the pair it requires at least 30 historical release observations, at least two policy-rate observations spanning 180 days with availability timestamps, and at least 10 calendar snapshots with observed-at timestamps. These are minimum admission checks, not proof of sufficient statistical power; the final report must still disclose actual per-period coverage and unseen-data sample sizes.


## Optional Algovex archive acquisition

`phoenix3/algovex_import.py` can acquire normalized first-print releases, observed calendar events and central-bank decision histories from Algovex. It uses `ALGOVEX_API_KEY` from the environment only; the key is never written to files or logs. The importer rejects non-PIT release rows, requires a provider first-seen timestamp for actuals, records a canonical SHA-256 hash for each raw provider row, and writes the three pair-specific CSV archives expected by `train_duka.py`.

Example after placing the API key in the local environment or an approved CI secret:

```bash
python -m phoenix3.algovex_import --pairs EURUSD GBPUSD --start 2025-01-01 --end 2027-01-01 --output macro_archive
python -m phoenix3.train_duka --pairs EURUSD GBPUSD --days 730 --macro-dir macro_archive
```

The provider's live API currently advertises a free tier with 90 days of history and 25 requests/day; Basic advertises one year, Pro two years, and Pro + Data full history/bulk export. The free tier is useful for integration testing but does not satisfy the 180-day policy-rate history plus two-year research target. No paid subscription is authorized or assumed. Provider responses must be inspected and all archive-admission checks must pass before training; an importer run alone is not a model-performance result.

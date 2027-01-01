# PHOENIX 3.0 PRO — Source of Truth and Release Contract

## Canonical ownership

- Canonical Git branch: `phoenix-3-0-pro`.
- All ongoing work must be integrated into that branch before it is considered part of the product.
- Android, web, API, worker, model research, feed ingestion, journal, settlement, daily review and Telegram are clients/adapters around one canonical service. No app- or bot-specific prediction implementation is permitted.
- Temporary feature branches may exist for review, but must be short-lived and merged back to the canonical branch after tests pass.
- The Railway development service must track this branch. Production must not be switched or deployed without explicit release authorisation.

## Canonical signal contract

- Instrument: `EURUSD_otc` only.
- Feed: authenticated Pocket Option session through the user-operated Android bridge; no fallback to ordinary FX feeds.
- Signal candle: completed M15 candle.
- Scheduled entry: 60 seconds after the M15 close.
- Execution reference: M1 open at the scheduled entry.
- Expiry: 15 minutes after entry, settled at the corresponding M1 close.
- Every decision is created once by the canonical inference service and persisted once in the journal.
- Dashboard status and Telegram delivery consume that same prediction ID and immutable decision payload.

## Pocket Option bridge security and integrity

- The bridge must never extract, persist, log, or upload session cookies, passwords, authentication tokens, account balances, or order controls.
- It may relay only the minimum market-data frames needed to derive the allowed EUR/USD OTC candle stream, plus source timestamps and feed-health metadata.
- The phone-to-cloud relay must authenticate independently, use TLS, enforce symbol allow-lists, rate limits, replay protection, payload bounds and freshness checks.
- The backend must verify source provenance and reject stale, duplicate, malformed or out-of-order data.
- No browser automation or feed spoofing; the user signs in normally in the official Pocket Option page.

## Learning and review

- Keep immutable raw feed data and a reproducible feature/label pipeline.
- Run scheduled background collection and daily review while the service is enabled; use persistent jobs/queues rather than an in-memory thread as the only scheduler.
- Separate active champion, candidate training, validation and locked holdout data.
- Train candidates on OTC-only data. Evaluate with walk-forward/purged chronological splits, locked holdout, sample size, signal coverage, confidence intervals, calibration, expectancy and appropriate baselines.
- A failed forecast is evidence to investigate, not an instruction to blindly change weights. Daily review proposes experiments; only independently validated candidates may be promoted.
- Persist job state, model hashes, data provenance, review reports and promotion audit records.

## Telegram

- Telegram must not call `predict_latest`, load a second model, collect a different feed or make an independent decision.
- Telegram consumes the canonical journal event by prediction ID, deduplicates delivery and records Telegram's delivery response.
- No signal is sent when the feed is unhealthy, the forecast is stale, or the canonical worker is not ready.
- Delivery must be verified end to end in a private test chat before enabling scheduled alerts.

## Completion gates

The product is not complete until all of the following pass in isolated development:

1. Authenticated Pocket Option EUR/USD OTC capture and reconnect/freshness tests.
2. Cloud relay with authentication, replay protection, schema validation and persistent canonical candle storage.
3. One canonical inference runtime and reproducible model artifact registry.
4. Continuous paper signal generation, journal creation, entry/expiry settlement and restart recovery.
5. OTC-only candidate training and daily review with locked-test safeguards.
6. Telegram receives the exact journaled decision and has a delivery audit.
7. Android and web controls start/stop the same backend workers and display real health.
8. CI, integration tests, security checks and an end-to-end paper soak test pass.
9. Production release is separately approved; no automatic promotion.

## Explicit current blockers

The secure cloud relay, persistent OTC runtime, M1/M15 candle assembler, daily review, scheduled settlement, OTC-only candidate training gate and Telegram journal client are now implemented on the canonical branch. They are not yet end-to-end verified because the updated bridge APK has not been installed against a real authenticated Pocket Option DEMO session, no OTC-only champion model has been trained/promoted, and the production Telegram delivery service has been connected to the development gateway, but end-to-end signal delivery remains unverified until a validated OTC model produces a journal entry. Keep these blockers red until the feed, worker, journal settlement and Telegram delivery all pass together in isolated development.

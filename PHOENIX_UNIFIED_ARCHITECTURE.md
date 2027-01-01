# PHOENIX Unified Engine — Architecture Decision

Status: approved research-branch direction; implementation and validation still required.
Branch: `phoenix-unified-research`
Base: `phoenix-3-research`

## Product decision

There is one product and one decision engine: **PHOENIX**. The PHOENIX 3 research brain and the PHOENIX 5.1 control-panel work are not to run as two competing bots. The stronger research and validation methods are integrated behind one inference interface; the control panel, prediction journal, daily review and Telegram adapter are clients of that same engine.

## Select the strongest components

### Retain from the PHOENIX 3 research engine
- The model tournament approach (logistic regression, ExtraTrees, histogram gradient boosting, and any additional candidates only when supported by tests).
- Causal M15 features plus correctly shifted/closed M1 execution features.
- Chronological train/calibration/selection partitions and a newest-month locked holdout.
- Purged split boundaries, frequency-matched random and simple baselines, Wilson confidence intervals, payout sensitivity, expectancy, coverage and losing-streak reporting.
- Candidate artifacts isolated from the active champion; explicit human approval for promotion.
- One inference contract that can report direction, confidence, decision tier and provenance.

### Retain from the PHOENIX 5.1 web-control work
- Mobile-first dashboard and installable PWA shell.
- Authenticated start/stop controls, durable prediction journal, result settlement and end-of-day review workflow.
- Telegram delivery verification and fail-closed service health controls.
- The Pocket Option Android bridge research only as a feed-acquisition experiment; it is not yet a proven cloud feed.

## Resolve incompatible assumptions (hard rules)

1. **No cross-feed training or model reuse.** PHOENIX 3 research includes ordinary FX feeds (Dukascopy BID and Biquote mid); PHOENIX 5.1 targets Pocket Option `EURUSD_otc`. Their price bases and market behaviour are not interchangeable. Existing ordinary-FX model weights, thresholds, metrics and calibration must never be represented as OTC-trained or loaded for OTC inference.
2. The initial operational target remains exactly `EURUSD_otc` from a verified Pocket Option source. If that feed is unavailable, stale, unauthenticated or provenance cannot be verified, the engine emits NO SIGNAL and records the feed fault. No Dukascopy, Biquote, iTick or other fallback is allowed for OTC live predictions.
3. Reuse PHOENIX 3's model architectures and validation methodology as candidate generators, but retrain every candidate from verified Pocket Option OTC candles and aligned execution prices. Compare candidates on identical chronological OTC partitions and identical settlement rules.
4. The exact contract for the current paper target must be fixed before evaluation (signal candle close, scheduled entry, expiry/settlement price, tie handling, missing-bar handling, payout assumption and costs). Do not mix PHOENIX 3's 60-second delayed-entry M1 settlement with a different 15-minute expiry convention.
5. A single policy/orchestrator chooses whether to issue BUY, SELL or NO SIGNAL. It must learn regime/technique applicability from out-of-sample evidence; it must not blindly average disagreeing models or stack every indicator. Model disagreement, low confidence, regime novelty or feed uncertainty may produce NO SIGNAL.
6. Candidate training is independent of the live signal loop. Candidates never overwrite the active champion. Promotion requires minimum sample coverage, positive net expectancy under a verified payout/cost assumption, a Wilson lower bound above break-even, stability across multiple walk-forward periods, and explicit approval.
7. Daily review may diagnose errors and queue experiments, but it cannot automatically rewrite live policy or promote a model from a single day's outcomes.
8. All operations remain paper/demo only. No broker order execution, martingale, or real-money activation.

## Single-system architecture

- **Feed adapter:** authenticated Pocket Option OTC source; strict symbol, timestamp, closed-bar, freshness and provenance validation.
- **Canonical OTC store:** immutable raw candles/ticks plus execution bars, source identity and collection diagnostics.
- **Feature/regime layer:** causal features and market-state descriptors computed from the same OTC feed.
- **Candidate laboratory:** PHOENIX 3 candidate model families and one-technique-at-a-time experiments, trained only on OTC data.
- **Validation gate:** purged walk-forward partitions, locked holdout, baselines, confidence intervals, coverage and expectancy.
- **Decision orchestrator:** one champion plus validated regime-aware policy; BUY/SELL/NO SIGNAL output.
- **Prediction journal/settlement:** persist each forecast before outcome, settle from the same verified OTC feed and show PASS/FAIL/DRAW.
- **Daily analyst:** explain failure modes, quantify recurring weaknesses, create isolated experiments; never self-promote.
- **Telegram adapter:** verified delivery of the same journaled decision; deduplication and delivery audit.
- **Control plane:** one mobile dashboard and one set of simple start/stop/review controls. Status must reflect actual worker health, not UI state.

## Integration order

1. Keep this branch isolated from production.
2. Port the dashboard/control plane and journal from the PHOENIX 5.1 work onto this newer PHOENIX 3 research base, resolving startup/API/test conflicts explicitly.
3. Implement and independently verify the Pocket Option OTC feed adapter. Do not claim cloud connectivity until authenticated end-to-end ticks/candles and recovery/freshness tests pass.
4. Implement the OTC canonical store and exact entry/settlement contract.
5. Adapt PHOENIX 3 candidate models to the OTC feature/data contract; retrain from scratch.
6. Run deterministic tests, feed-integrity tests, candidate validation and full paper end-to-end tests.
7. Verify Telegram delivery, prediction journaling, settlement and daily review end to end.
8. Deploy only to a separate development Railway environment/service. Production remains untouched until explicitly authorized.

## Completion criteria

The system is not complete because the dashboard renders or CI passes. Completion requires real verified Pocket Option OTC data, independently trained OTC candidates, locked unseen-data evidence, successful signal and training button tests, prediction settlement, daily review, Telegram delivery audit, persistent storage, and an isolated deployment health check. Report measured results with sample counts and uncertainty; never promise a target accuracy.

# Engine 3.0 Pro — Unified Architecture

Status: approved research-branch direction; implementation and validation still required.
Branch: `phoenix-unified-research`
Base: `phoenix-3-research`

## Product identity and source-of-truth priority

The sole product and decision engine is **Engine 3.0 Pro**. Engine 3.0 Pro is the authoritative foundation for the prediction brain because its research engine is the more developed and efficient base. legacy component set is a component donor only: port its useful mobile dashboard, control API, prediction journal, OTC collection/training infrastructure and Telegram delivery scaffolding into the Engine 3.0 Pro foundation. Do not replace, fork, or run a second legacy component set prediction engine.

The app, Telegram bot and every signal must call the same unified inference service and receive the same recorded decision. There must be one active champion, one policy/orchestrator, one canonical prediction journal and one source of truth for outcomes. No duplicated independent signal logic in the frontend, Telegram formatter or worker.

## Select the strongest components

### Engine 3.0 Pro is the core — retain and optimise its research engine
- The model tournament approach (logistic regression, ExtraTrees, histogram gradient boosting, and any additional candidates only when supported by tests).
- Causal M15 features plus correctly shifted/closed M1 execution features.
- Chronological train/calibration/selection partitions and a newest-month locked holdout.
- Purged split boundaries, frequency-matched random and simple baselines, Wilson confidence intervals, payout sensitivity, expectancy, coverage and losing-streak reporting.
- Candidate artifacts isolated from the active champion; explicit human approval for promotion.
- One inference contract that can report direction, confidence, decision tier and provenance.

### legacy component set is a donor of useful application infrastructure only
- Mobile-first dashboard and installable PWA shell.
- Authenticated start/stop controls, durable prediction journal, result settlement and end-of-day review workflow.
- Telegram delivery verification and fail-closed service health controls.
- The Pocket Option Android bridge research only as a feed-acquisition experiment; it is not yet a proven cloud feed.

## Resolve incompatible assumptions (hard rules)

1. **No cross-feed training or model reuse.** Engine 3.0 Pro research includes ordinary FX feeds (Dukascopy BID and Biquote mid); legacy component set targets Pocket Option `EURUSD_otc`. Their price bases and market behaviour are not interchangeable. Existing ordinary-FX model weights, thresholds, metrics and calibration must never be represented as OTC-trained or loaded for OTC inference.
2. The initial operational target remains exactly `EURUSD_otc` from a verified Pocket Option source. If that feed is unavailable, stale, unauthenticated or provenance cannot be verified, the engine emits NO SIGNAL and records the feed fault. No Dukascopy, Biquote, iTick or other fallback is allowed for OTC live predictions.
3. Reuse Engine 3.0 Pro's model architectures and validation methodology as candidate generators, but retrain every candidate from verified Pocket Option OTC candles and aligned execution prices. Compare candidates on identical chronological OTC partitions and identical settlement rules.
4. The exact contract for the current paper target must be fixed before evaluation (signal candle close, scheduled entry, expiry/settlement price, tie handling, missing-bar handling, payout assumption and costs). Do not mix Engine 3.0 Pro's 60-second delayed-entry M1 settlement with a different 15-minute expiry convention.
5. A single policy/orchestrator chooses whether to issue BUY, SELL or NO SIGNAL. It must learn regime/technique applicability from out-of-sample evidence; it must not blindly average disagreeing models or stack every indicator. Model disagreement, low confidence, regime novelty or feed uncertainty may produce NO SIGNAL.
6. Candidate training is independent of the live signal loop. Candidates never overwrite the active champion. Promotion requires minimum sample coverage, positive net expectancy under a verified payout/cost assumption, a Wilson lower bound above break-even, stability across multiple walk-forward periods, and explicit approval.
7. Daily review may diagnose errors and queue experiments, but it cannot automatically rewrite live policy or promote a model from a single day's outcomes.
8. All operations remain paper/demo only. No broker order execution, martingale, or real-money activation.

## Single-system architecture

- **Feed adapter:** authenticated Pocket Option OTC source; strict symbol, timestamp, closed-bar, freshness and provenance validation.
- **Canonical OTC store:** immutable raw candles/ticks plus execution bars, source identity and collection diagnostics.
- **Feature/regime layer:** causal features and market-state descriptors computed from the same OTC feed.
- **Candidate laboratory:** Engine 3.0 Pro candidate model families and one-technique-at-a-time experiments, trained only on OTC data.
- **Validation gate:** purged walk-forward partitions, locked holdout, baselines, confidence intervals, coverage and expectancy.
- **Decision orchestrator:** one champion plus validated regime-aware policy; BUY/SELL/NO SIGNAL output.
- **Prediction journal/settlement:** persist each forecast before outcome, settle from the same verified OTC feed and show PASS/FAIL/DRAW.
- **Daily analyst:** explain failure modes, quantify recurring weaknesses, create isolated experiments; never self-promote.
- **Telegram adapter:** verified delivery of the same journaled decision; deduplication and delivery audit.
- **Control plane:** one mobile dashboard and one set of simple start/stop/review controls. Status must reflect actual worker health, not UI state.

## Integration order

1. Keep this branch isolated from production.
2. Treat Engine 3.0 Pro as the source of truth for inference, model selection, calibration, validation and prediction policy. Profile and optimise this engine without weakening its safeguards.
3. Port only the useful dashboard/control plane, prediction journal, OTC-specific data/training scaffolding and Telegram delivery infrastructure from legacy component set onto the Engine 3.0 Pro base. Resolve startup/API/test conflicts explicitly; discard inferior or duplicated 5.1 prediction logic.
4. Ensure the web dashboard, signal worker and Telegram bot call one shared inference/service layer and journal each prediction once.
5. Implement and independently verify the Pocket Option OTC feed adapter. Do not claim cloud connectivity until authenticated end-to-end ticks/candles and recovery/freshness tests pass.
6. Implement the OTC canonical store and exact entry/settlement contract.
7. Adapt Engine 3.0 Pro candidate models to the OTC feature/data contract; retrain from scratch.
8. Run deterministic tests, feed-integrity tests, candidate validation and full paper end-to-end tests.
9. Verify Telegram delivery, prediction journaling, settlement and daily review end to end.
10. Deploy only to a separate development Railway environment/service. Production remains untouched until explicitly authorized.

## Unified runtime contract

- A single internal inference API accepts a validated feed snapshot and returns the canonical prediction object.
- The signal worker records that object in the journal, then passes the same object to Telegram delivery. The dashboard reads that journal/status; it must not independently calculate or reinterpret signals.
- Start/stop buttons control the same backend workers and expose actual health/last-heartbeat state.
- Daily review reads settled journal records and proposes isolated experiments; it cannot silently change the live champion or decision thresholds.
- Any compatibility adapter must preserve the Engine 3.0 Pro core decision semantics and be covered by parity tests.
3. Implement and independently verify the Pocket Option OTC feed adapter. Do not claim cloud connectivity until authenticated end-to-end ticks/candles and recovery/freshness tests pass.
4. Implement the OTC canonical store and exact entry/settlement contract.
5. Adapt Engine 3.0 Pro candidate models to the OTC feature/data contract; retrain from scratch.
6. Run deterministic tests, feed-integrity tests, candidate validation and full paper end-to-end tests.
7. Verify Telegram delivery, prediction journaling, settlement and daily review end to end.
8. Deploy only to a separate development Railway environment/service. Production remains untouched until explicitly authorized.

## Completion criteria

The system is not complete because the dashboard renders or CI passes. Completion requires real verified Pocket Option OTC data, independently trained OTC candidates, locked unseen-data evidence, successful signal and training button tests, prediction settlement, daily review, Telegram delivery audit, persistent storage, and an isolated deployment health check. Report measured results with sample counts and uncertainty; never promise a target accuracy.


## Full-stack unification and button preservation

The unification applies to the entire application, not only the prediction engine or Telegram bot. The mobile app frontend, backend/API, signal scheduler/worker, OTC feed adapter, training jobs, prediction journal, outcome settlement, daily review and Telegram bot must all be parts of the same Engine 3.0 Pro system and share the same backend services, database contracts and canonical prediction records. Do not leave the dashboard attached to a separate legacy component set backend or create a parallel API/runtime.

Preserve the existing dashboard buttons as normal, straightforward controls. Do not replace them with unusual widgets, animated controls, a different interaction pattern or decorative-only buttons. Keep their familiar labels, placement and expected behavior wherever possible; connect each to the unified backend and show truthful running/stopped/error status. A button must perform its real backend action and must not report success when the worker or job did not start/stop. Only change button appearance or behavior when a specific functional fix requires it.



## Cross-platform update and release contract

This is a mandatory product-wide rule: **one canonical Engine 3.0 Pro system, one release source of truth**.

- The deployed backend/API, canonical database, inference service, active champion/policy, feed adapter, journal, settlement service and Telegram delivery adapter are shared services. Android and web are clients of that same deployed system; neither client contains an independent prediction implementation.
- Every signal is generated once by the canonical signal worker, persisted once, and then read by the dashboard and delivered by Telegram from that same journal record.
- A web/dashboard release is deployed to the canonical dashboard origin. The Android shell must load that same origin, so dashboard changes become visible in the installed app without requiring users to install a new APK.
- Backend, inference, feed, journal, settlement, learning and Telegram changes are deployed as one compatible backend release. API contracts are versioned and compatibility-tested against both web and Android clients.
- Native Android changes (launcher icon, native screens, permissions, WebView/container behavior, app metadata) require a new Android build and release artifact. App-related source changes must run Android CI; a green CI run is not a substitute for backend integration tests.
- No component may be updated in isolation if that would leave the app, API, database, inference service or Telegram on incompatible contracts. Use one release manifest/commit SHA and report the exact components deployed.
- Before a release is called complete, run API contract tests, client compatibility tests, signal-parity tests (dashboard and Telegram show the same journal ID and decision), journal/settlement tests, feed provenance/freshness tests, and Android build verification.
- If any shared service is unavailable or a contract is incompatible, clients must show a clear unavailable/error state; never display fabricated live status or stale signals as current.
- Production remains protected: changes are built and verified on the isolated development branch/environment first. No production deployment, branch merge or live trading activation without explicit authorization.

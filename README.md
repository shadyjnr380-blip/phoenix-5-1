# PHOENIX 3.0 PRO

**Canonical development branch:** `phoenix-3-0-pro`

PHOENIX 3.0 PRO is a paper-only FX research and forecasting system. The canonical branch is the source of truth for ongoing development. Android, web, API, model research, journal, review services and Telegram integration must converge on one shared prediction service and one prediction record.

## Current verified state

- The canonical development branch is `phoenix-3-0-pro`.
- The isolated Railway development gateway is connected to that branch.
- The Android client is a bundled dashboard client; it does not contain an independent prediction model.
- The Pocket Option Android bridge now includes a secure read-only cloud relay for EURUSD_otc live ticks and historical M1/M15 candles; its updated APK still requires a real-device authenticated-session test.
- The canonical Telegram client now reads only the shared prediction journal and has no local predictor. The production Railway bot has not yet been switched to this branch.
- Live Pocket Option EUR/USD OTC signals are disabled until the authenticated feed, canonical runtime, settlement and Telegram delivery pass end-to-end tests.

## Safety and evidence rules

- Paper/demo only. No broker order execution, real-money trading, martingale or production promotion.
- Only verified Pocket Option `EURUSD_otc` data may power the requested OTC signal contract. No silent fallback to ordinary FX, Dukascopy, iTick or another feed.
- Reject stale, unauthenticated, malformed or wrongly-symbolled data. If the feed is unavailable, produce no trade signal.
- Every forecast must be timestamped and journaled once. Telegram and dashboard must read that same record.
- Learning is continuous in the research sense: collect and label outcomes, run scheduled reviews, train isolated candidates, and evaluate them on chronological validation and locked unseen data. Never rewrite the active model from a single outcome or promote a candidate without passing validation.
- Report measured accuracy with sample count, coverage, confidence intervals and baseline comparisons. No accuracy or profitability is promised.

## Development

Use the canonical branch for all new work and releases. Feature branches are temporary review branches only; merge their validated changes into `phoenix-3-0-pro`. Do not deploy directly from legacy or experimental branches. Keep production isolated until a separately authorised release.

The repository contains historical/legacy components. Their presence does not make them part of the canonical runtime. In particular, do not wire the existing iTick Telegram predictor into the Pocket Option OTC contract.

## Local research checks

```bash
python -m pip install -r phoenix3/requirements.txt pytest
python -m compileall -q phoenix3
python -m pytest -q phoenix3/tests
```

See [PHOENIX_UNIFIED_ARCHITECTURE.md](PHOENIX_UNIFIED_ARCHITECTURE.md), [PHOENIX_3_0_PRO_SOURCE_OF_TRUTH.md](PHOENIX_3_0_PRO_SOURCE_OF_TRUTH.md), and [PHOENIX_3_0_PRO_BRANCH_POLICY.md](PHOENIX_3_0_PRO_BRANCH_POLICY.md) for the architecture, remaining verification gates and branch policy.

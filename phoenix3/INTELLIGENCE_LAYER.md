# PHOENIX 3 intelligence layer

This research-only layer adds reusable, testable intelligence controls without
changing the active model or production runtime configuration.

## Included capabilities

- **Outcome-based adaptation proposal:** after newly matured outcomes are
  verified, PHOENIX computes member-weight proposals from immutable per-member
  probability snapshots using multiclass Brier loss. It requires at least 100
  verified outcomes, shrinks weights toward equal weighting, and persists a
  deduplicated `PROPOSED_NOT_APPLIED` record. It never rewrites active weights
  or model artifacts.
- **Market regimes:** `classify_regime` describes trend efficiency and optional
  volatility bands. Current inference exposes a trend regime label; the initial
  default trend cutoffs are diagnostic and must be replaced with development-
  partition cutoffs before using regime-specific trade policy.
- **Confidence calibration:** `calibration_report` reports multiclass Brier,
  log loss and top-label reliability bins from supplied matured outcomes.
  Forecast confidence remains relative directional conviction, not a win rate.
- **Model competition:** existing walk-forward tournament and specialist
  diagnostics remain in place. `challenger_decision` adds a conservative,
  explicit gate requiring at least 100 unseen signals, observed win rate >=60%,
  Wilson lower bound >50%, improved expectancy and improved Brier score.
  Human approval is still required.
- **Data integrity and delivery timing:** live inference returns timestamp, gap,
  OHLC and finite-value integrity flags. Scheduled alerts are suppressed when
  fewer than 30 seconds remain before the planned entry. The outcome ledger
  records Telegram API acceptance time and delay relative to the entry time,
  allowing late alerts to be audited. Existing strict candle validation still
  blocks impossible OHLC and malformed timestamps.
- **Deterioration monitoring:** `deterioration_report` checks a recent window
  of decisive matured outcomes against a baseline and reports insufficient
  evidence rather than alarming on tiny samples.
- **Prediction explanation:** live inference now returns the market regime,
  member votes, relative confidence, WAIT probability, data-health status and
  a plain-language explanation. This is an evidence summary, not causal feature
  attribution.

## Important operational boundary

The current Railway active model remains unchanged. Candidate training is
isolated from the active model directory. The adaptation helper does not yet
automatically feed the ledger into a live retraining or model-promotion loop;
that requires verified per-member prediction snapshots to be persisted and
joined to matured outcomes. Do not claim the active model is continuously
learning or auto-improving until that data path is implemented, tested and
observed in runtime. No model is automatically promoted.

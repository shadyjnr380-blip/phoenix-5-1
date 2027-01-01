# PHOENIX 3.0 PRO — Branch consolidation

**Single source of truth:** `phoenix-3-0-pro`

All new application, model, feed, Android, API, journal, learning/review and Telegram changes must be committed to `phoenix-3-0-pro`. The isolated Railway development gateway and the new Android build workflows are wired to this branch.

## Consolidation decisions

- `feature/pocket-bridge-android`: copied into the canonical branch and extended with the secure Pocket Option DEMO OTC cloud relay and history-candle upload.
- `feature/phoenix-web-control`: its web control/API work was brought into the canonical gateway; obsolete independent adapters were replaced by the shared `phoenix3.pocket_option_runtime`.
- `phoenix-3-expired-forecast-guard`: expired-forecast protection was integrated into the canonical Telegram client.
- `phoenix-3-model-policy-feature-performance`: the feature-frame performance improvement and qualified-signal validation/reporting safeguards are retained in the canonical model branch.
- `phoenix-3-scoring-isolation-fix`: scoring isolation is covered by the canonical single-symbol journal key and regression workflow.
- `phoenix-3-timing-settlement-fixes`: canonical settlement uses the scheduled entry M1 open and expiry M1 close; it does not require unrelated intermediate candles.
- `phoenix-3-telegram-polling-hotfix`: Telegram webhook cleanup is integrated; the old independent prediction code was intentionally not merged back.
- `phoenix-3-research` and `phoenix-unified-research`: historical ancestors of the current research line; no additional ahead commits need merging into the canonical branch.
- `Pheonix-2.0`: obsolete historical line; do not merge into PHOENIX 3.0 PRO.

## Historical branches

The remaining feature/research branches are retained as read-only history until their contents have been reviewed. Do not develop new work on them and do not merge them wholesale: some contain legacy iTick prediction paths or older multi-pair Telegram logic that would reintroduce split-brain behavior.

The GitHub connector available to this workspace can create branches and review/close pull requests, but does not expose repository default-branch changes, branch renames or branch deletion. Therefore the old refs are not deleted or renamed by this consolidation. The canonical branch and Railway development source are already set to `phoenix-3-0-pro`; the repository default branch/ref cleanup remains a one-time GitHub settings task.

## Deployment boundaries

- Railway development gateway: follows `phoenix-3-0-pro`.
- Railway Telegram delivery service: now follows `phoenix-3-0-pro` and runs only the delivery client, connected to the isolated development gateway with a scoped read-only key. The old Biquote/iTick collector process is no longer started. Signal delivery remains gated until the OTC feed and champion model are verified.
- Vercel is not part of the verified PHOENIX deployment path in this repository; the verified hosting path is Railway. No Vercel deployment was changed.

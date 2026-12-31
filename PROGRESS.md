# PHOENIX progress log

Last updated: 2026-12-31

## Current scope (latest user instructions)
- Prediction-only signals: BUY / SELL / WAIT.
- Demo account only; no live order execution.
- No martingale, stake doubling, or OTC pairs.
- No secrets, API keys, passwords, cookies, or session tokens in GitHub.
- Before any backtest: confirm the user's currency pairs, expiry, and payout percentage.
- Never claim a win rate or test result unless the exact test was actually run and its output recorded.
- Read this file before each new work session.

## Repository and safe working area
- Repository: shadyjnr380-blip/phoenix-5-1
- Research branch: phoenix-3-research
- Draft PR: https://github.com/shadyjnr380-blip/phoenix-5-1/pull/2
- Existing PHOENIX 5.1 / production Telegram bot must remain untouched unless explicitly approved.
- Do not merge or deploy without explicit approval.

## Work attempted
1. Created isolated PHOENIX 3 research engine with BUY / SELL / WAIT probabilities, multiple model families, chronological purged splits, calibration and payout-aware selection.
2. Added candidate technical features: MACD, CCI, Awesome Oscillator and Parabolic SAR, alongside EMA/RSI/ATR and price-action features.
3. Added a separate OTC history adapter and workflow in an earlier iteration. This is now OUT OF SCOPE because the latest user instruction explicitly says no OTC pairs. Do not use OTC data or OTC-specific workflow for the user's requested tests.
4. Added a Dukascopy ordinary-FX research route. Ordinary FX data is not a substitute for broker OTC prices; OTC is excluded anyway under current scope.
5. Reviewed open-source projects for ideas. Do not copy code or datasets without checking their licences. Add candidate ideas one at a time and retain only after passing the user's multi-period comparison rule.
6. Previous CI runs passed on earlier commits (for example PHOENIX 3 checks on commit 7c0ef4b and repository checks on commit e650c52). Latest commit's tests have not yet been confirmed as passing. Do not describe the current branch as fully validated.
7. Attempted to read PROGRESS.md at the start of this session; it did not exist on phoenix-3-research or Pheonix-2.0. This file is being created now.

## Verified results
- No trading performance result has been established for the user's selected pairs, expiry, or payout.
- No win rate, confidence interval, profit, or losing streak should be reported yet.
- No locked-month test has been run.
- No live signal log has accumulated 300 outcomes.
- No live market feed or 24/7 learning process should be claimed as operational.

## Required next steps
1. Ask the user for exact non-OTC pairs, expiry time, and payout percentage before any backtest.
2. Audit the actual current bot and data pipeline for unfinished candles, look-ahead/repainting, entry timing, expiry alignment, and payout maths. Read code and tests before changing anything.
3. Define and run one fixed baseline: enter at next candle open; resolve at the specified expiry; account for payout and ties/invalid bars explicitly.
4. Split by date, reserve the newest month untouched, and run walk-forward validation on earlier periods.
5. Add one sourced candidate improvement at a time. Keep it only if it beats baseline in at least three separate periods.
6. Test WAIT filters, random-signal comparisons, parameter sensitivity, and a 3-second entry delay.
7. Only after all prior checks, evaluate the locked month once.
8. Log every signal before its outcome is known. After 300 matured signals, compare forward performance with the validated baseline.
9. Report exact commands and ask the user for output whenever a test cannot be run directly. Never invent results.

## Security and risk controls
- No keys or credentials in source, commits, issues, logs, or chat.
- Demo/paper testing only.
- No martingale or stake escalation.
- No live order execution.
- No automatic model promotion without forward validation and rollback.

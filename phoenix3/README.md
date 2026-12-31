# PHOENIX 3 — ordinary-FX research only

PHOENIX 3 is an isolated research engine for EUR/USD only, using standard non-OTC FX data. It does not place orders and does not replace PHOENIX 5.1/2.0 or the production Telegram bot.

## Safety and scope

- EUR/USD only; BUY / SELL / WAIT (displayed as NO SIGNAL when no directional threshold is met).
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
python -m phoenix3.train_duka --pairs EURUSD --days 365 --expiry-bars 1
```

## Research protocol

1. Audit candle timestamps, closed-candle handling, data gaps, and causal feature construction.
2. Define the execution convention explicitly: enter at the next candle open; settle at the expiry candle close; document ties and invalid bars.
3. Keep the newest month locked. Use chronological walk-forward validation on earlier data.
4. Compare against a simple baseline and a frequency-matched random directional baseline.
5. Add one sourced candidate feature or filter at a time. Retain only if it beats the current baseline in at least three distinct periods.
6. Test WAIT filters, parameter sensitivity, and delayed entry.
7. Report trade count, accuracy, Wilson 95% interval, payout break-even, net stake-unit expectancy, and longest losing streak.
8. Log every paper signal before its outcome is known. Never promote automatically.

## Model design

The current research prototype contains logistic regression, ExtraTrees and histogram gradient boosting candidates; EMA/RSI/ATR/price-action features; and separate chronological partitions. Deterministic execution/label tests currently pass, but no trading-performance backtest has been run. Training defaults to a 50% research payout assumption, clearly identified as unverified; there is no scheduled automatic retraining. See the repository `PROGRESS.md` for the exact status.

All results are feed-specific. No model can promise 100% accuracy or guaranteed profits.

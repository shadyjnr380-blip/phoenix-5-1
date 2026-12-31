# PHOENIX 3 — open-source review and design decisions

Reviewed public projects:
- ChipaDevTeam/BinaryOptionsTools-v2: useful reference for Pocket Option candle history, tick history and gap-aware live candle streaming. Its browser/session-based connection is unofficial and depends on a valid SSID; PHOENIX keeps it as an optional future adapter, not a required dependency.
- otcharts/pocket-option-api and otcharts/otcharts-python: read-only Pocket Option OTC data API; exact venue/symbol catalogue, historical paging, stream-based live prices, explicit clock handling and rate-limit awareness. The API is independent of Pocket Option and requires its own API key. Historical paging is plan-gated.
- maincharactermotion/PO-Bot: candidate technical feature ideas include MACD, CCI, Awesome Oscillator and Parabolic SAR. PHOENIX independently implements normalized variants in features.py and tests their incremental value rather than copying code or assuming indicators predict direction.
- verihold/samples: useful CSV format and handling of Pocket Option OTC candle files, with UTC timestamps and no volume.
- maincharactermotion/PO-Bot also contains small 1m/5m files named for OTC symbols. They were inspected as a possible historical source, but not copied or used for training because the repository does not provide an explicit data licence and the files are short fragments rather than a sufficiently broad verified archive.

Rejected patterns:
- Random train_test_split on sequential candles: leaks adjacent market regimes and produces optimistic estimates. PHOENIX uses chronological, purged partitions.
- Training repeatedly on a tiny recent window and reporting its random holdout accuracy.
- Selenium-driven browser clicking and auto-execution.
- Treating ordinary FX candles as equivalent to broker-generated OTC prices.
- Assuming OTC candles have traded volume; missing volume is represented explicitly, never fabricated.

Licensing:
- PHOENIX's feature calculations are independently implemented. Do not copy third-party source files wholesale. Respect each project's license and preserve attribution if any code is later reused.

Data policy:
- Every report records its feed type. A PO OTC model is trained and evaluated only on PO OTC candles. Dukascopy BID models remain separate research models.
- OTCharts is third-party and not affiliated with Pocket Option. It is read-only and does not execute trades.

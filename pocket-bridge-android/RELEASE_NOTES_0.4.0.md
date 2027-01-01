# PHOENIX 3.0 PRO Android release 0.4.0

This release contains two installable Android APKs:
- Pocket Bridge: read-only Pocket Option DEMO WebSocket bridge and foreground relay.
- Control: remote Telegram prediction notification switch, central brain status, and canonical prediction journal.

The bridge only marks authentication after observing the exact `successauth` Socket.IO event. If Pocket Option changes or wraps its authentication event, the status remains unconfirmed until diagnostics identify the genuine event. The APK does not execute trades.

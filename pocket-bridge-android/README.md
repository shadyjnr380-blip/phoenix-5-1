# PHOENIX POCKET BRIDGE (Android)

An isolated, read-only Android WebView bridge for observing Pocket Option's logged-in DEMO WebSocket stream and exposing received frames to PHOENIX over loopback on the same phone.

## Privacy and safety
- The user signs in manually. The app does not read, request, store, print, or transmit passwords, cookies, session tokens, or account identifiers.
- Read-only: no trade execution or account actions.
- The local API binds only to 127.0.0.1:8765; it is not exposed to the LAN or public internet.
- The PHOENIX production listener and existing data files are not modified.

## Current prototype scope
The app installs a document-start WebSocket observer on Pocket Option pages, records incoming Socket.IO text frames and binary attachments, and exposes diagnostic endpoints. It detects successauth, updateStream, and updateHistoryNewFast when received as text Socket.IO events.

**Important:** Pocket Option's exact OTC price payload and binary attachment schema have not yet been independently verified. Until decoded and compared with the visible DEMO chart, /latest is a raw event envelope, not a normalized EUR/USD price. Do not treat it as a validated price feed yet.

## Local API
- GET http://127.0.0.1:8765/health
- GET http://127.0.0.1:8765/latest
- GET http://127.0.0.1:8765/events?after=0

Keep the app open while observing the feed. Sign in to DEMO normally inside the app and select EUR/USD OTC. Never paste credentials into Termux or diagnostic output.

## Build
GitHub Actions builds app-debug.apk on pushes to feature/pocket-bridge-android and on manual dispatch. This is a debug testing build, not a Play Store release.

Build note: diagnostics now isolate the Pocket Option demo WebSocket host.

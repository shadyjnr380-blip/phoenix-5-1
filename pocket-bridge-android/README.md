# PHOENIX 3.0 PRO — Pocket Option Bridge (Android)

A read-only Android WebView bridge that observes only EURUSD_otc price ticks from the user's authenticated Pocket Option DEMO session and securely relays those ticks to the canonical PHOENIX 3.0 PRO cloud feed endpoint.

## Privacy and safety
- The user signs in manually. The app does not read, request, store, print, or transmit passwords, cookies, session tokens, or account identifiers.
- Read-only: no trade execution or account actions.
- The diagnostic API binds only to 127.0.0.1:8765. Market ticks are sent outbound over TLS to the isolated PHOENIX development gateway; no account credentials or cookies are uploaded.
- Only the isolated PHOENIX development gateway receives ticks. Production remains untouched.

## Current prototype scope
The app installs a document-start WebSocket observer on Pocket Option pages, detects the DEMO authentication confirmation, parses EURUSD_otc price ticks from the observed updateStream binary attachment, and relays only timestamp + price + feed-health metadata. It never forwards raw frames or authentication material.

**Important:** Pocket Option's exact OTC price payload and binary attachment schema have not yet been independently verified. Until decoded and compared with the visible DEMO chart, /latest is a raw event envelope, not a normalized EUR/USD price. Do not treat it as a validated price feed yet.

## Cloud relay
Tap **Connect cloud** once and enter the same private PHOENIX dashboard access key. The app derives and stores a feed-only HMAC key; it does not persist the dashboard key. While connected, a foreground notification and partial wake lock keep the read-only bridge active with the screen off; use **Stop relay** to release it. Keep the phone charging during long sessions. Sign in to Pocket Option DEMO normally and open EUR/USD OTC. The relay accepts only the allow-listed Pocket Option DEMO WebSocket host and fresh EURUSD_otc ticks.

## Local API
- GET http://127.0.0.1:8765/health
- GET http://127.0.0.1:8765/latest
- GET http://127.0.0.1:8765/events?after=0

Keep the bridge app open while the feed is connected; the foreground relay is designed for overnight capture, but OEM battery-management behavior still requires real-device validation. Sign in to DEMO normally inside the app and select EUR/USD OTC. Never paste Pocket Option credentials into Termux or diagnostic output.

## Build
GitHub Actions builds app-debug.apk on pushes to feature/pocket-bridge-android and on manual dispatch. This is a debug testing build, not a Play Store release.

Build note: diagnostics now isolate the Pocket Option demo WebSocket host.

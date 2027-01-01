# ENGINE 3.0 PRO Android client

The Android application is a native shell around the canonical ENGINE 3.0 PRO HTTPS dashboard. It must point to the same deployed dashboard origin used by web users. It must not contain a separate prediction engine or its own signal source.

## Update behavior

- Dashboard/UI changes become visible in the installed app when the shared dashboard is deployed to the configured origin; users do not need a new APK for ordinary web UI updates.
- Backend, market-feed, inference, journal, settlement, learning and Telegram changes must be deployed together as a compatible shared backend release.
- Native Android changes require a new APK build and release.
- Android CI is triggered for changes to Android, web, engine, and shared runtime files so client compatibility and packaging are checked together.

## Security and operational limits

- HTTPS only; cleartext HTTP is blocked.
- No API keys, bot tokens, passwords, cookies or broker credentials are embedded in the APK.
- The APK shell alone does not provide a backend, authenticated feed, authentication service or trading logic.
- Operational signals remain paper/demo only; no broker order execution or real-money trading.

Build with Android SDK 35 and Gradle 8.9:
`gradle --no-daemon -p android :app:assembleDebug`

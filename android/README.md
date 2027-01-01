# ENGINE 3.0 PRO Android shell

This Android project packages the unified HTTPS dashboard in an installable Android app shell. On first launch, enter the HTTPS dashboard URL supplied by the separate development deployment. The address is saved locally and can be changed by clearing app data.

Security and current limitations:
- HTTPS only; cleartext HTTP is blocked.
- No API keys, bot tokens, passwords or broker credentials are embedded in the APK.
- The app shell does not provide the backend, feed connection, authentication service or trading logic.
- It becomes operational only after the unified dashboard/API is deployed and verified.
- Paper/demo only; it does not execute broker orders.

Build locally with Android SDK 35 and Gradle 8.9:
`gradle --no-daemon -p android :app:assembleDebug`


Build pipeline: `.github/workflows/engine30pro-android.yml` creates a debug APK artifact after Android SDK setup and Gradle compilation pass. A failed first SDK setup was corrected; the next run must verify the APK output before it can be shared.

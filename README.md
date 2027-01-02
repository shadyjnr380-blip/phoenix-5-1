# PHOENIX INTELLIGENCE 3.0 PRO — POWERED BY VIN

Independent Android UI project. This build deliberately excludes backend integration so another developer can own that work separately.

## Visual identity
- Cinematic bull-versus-bear splash artwork.
- Deep navy / near-black environment, electric green bullish accents, fiery red bearish accents, gold branding.
- Static hero artwork; animated progress treatment only.
- Separate trading dashboard and module screens.
- Adaptive launcher icon artwork.

## Android identity
- Application ID: `com.vin.phoenixintelligence`
- Version: `3.0.0` (`versionCode` 300)
- Kotlin + Jetpack Compose
- Minimum Android: API 26
- Compile/target SDK: 35

## Backend boundary
No backend calls, credentials, or fabricated market data are included in this build. Dashboard values are explicitly unavailable until the separate backend integration is completed. Telegram, learning, and prediction screens communicate their disconnected state honestly.

## Build
A GitHub Actions workflow is included at `.github/workflows/android-build.yml`. It installs JDK 17, Android SDK 35 and Gradle 8.9, then runs `gradle :app:assembleDebug` and uploads the APK artifact.

The current execution environment has no Gradle or Android SDK installed, so an APK cannot be compiled or verified here. Open in Android Studio with JDK 17 and Android SDK 35, or run the included workflow in GitHub Actions.

## Remaining work
1. Compile and resolve any toolchain-specific issues.
2. Add Compose UI tests and device validation.
3. Add verified backend integration in a separate development handoff.
4. Add secure authentication only after the backend's real auth contract is known.

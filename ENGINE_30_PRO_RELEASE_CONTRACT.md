# ENGINE 3.0 PRO — Cross-platform release contract

## Non-negotiable rule

One canonical backend, one database contract, one inference service, one champion/policy, one signal worker, one prediction journal and one outcome settlement path power every client and integration.

## Update propagation

| Change | How it reaches users |
|---|---|
| Web dashboard/UI | Deploy the canonical dashboard origin; Android loads the same origin and receives the update without an APK reinstall. |
| Backend/API or prediction engine | Deploy the shared backend as one compatible release; Android, web and Telegram consume the same service. |
| Feed, journal, settlement or learning | Update shared backend services and schema compatibly; no client-side copies of this logic. |
| Telegram delivery | Update the shared Telegram adapter; it sends the same persisted prediction shown in the app. |
| Native Android feature or app metadata | Build and distribute a new APK. |

## Release gates

1. Build and test on the isolated development branch/environment.
2. Validate authenticated Pocket Option EURUSD_otc provenance, freshness, symbol and closed-bar integrity. No ordinary-FX fallback.
3. Verify a single prediction is written once and the dashboard and Telegram show the same journal ID, direction, timestamp and policy version.
4. Verify settlement and PASS/FAIL/DRAW are derived from the canonical OTC execution data and fixed expiry contract.
5. Verify start/stop controls against real worker health and durable state.
6. Verify candidate training cannot overwrite the champion; promotion requires locked unseen-data evidence and explicit approval.
7. Run API/client compatibility tests and Android build CI.
8. Record the commit SHA, schema/API version and deployed component versions for every release.

## Safety

- Paper/demo only. No broker order execution, martingale or real-money activation.
- Never claim a feed, service, button or integration is live without end-to-end evidence.
- Never embed credentials in an APK or ask the user to paste secrets into chat.
- Do not modify production Railway resources, merge branches, publish releases or deploy production without explicit user authorization.

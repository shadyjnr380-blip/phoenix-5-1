"""Point-in-time macroeconomic features for PHOENIX 3.

This module is provider-neutral: callers supply timestamped releases, policy-rate
observations and scheduled events. Every feature is computed as-of each decision
timestamp; future releases and future rate observations are never visible.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

PAIRS = {"EURUSD": ("EUR", "USD"), "GBPUSD": ("GBP", "USD")}
RELEASE_COLUMNS = {"timestamp", "currency", "indicator", "actual", "consensus"}
RATE_COLUMNS = {"timestamp", "currency", "policy_rate"}
EVENT_COLUMNS = {"timestamp", "currency", "importance"}


def _utc_times(values, name):
    parsed = pd.to_datetime(values, utc=True, errors="coerce")
    if pd.isna(parsed).any():
        raise ValueError(f"{name} contains invalid timestamps")
    return parsed


def _validate_frame(frame, required, name):
    if frame is None:
        return pd.DataFrame(columns=sorted(required))
    if not isinstance(frame, pd.DataFrame):
        raise TypeError(f"{name} must be a pandas DataFrame")
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"{name} missing columns: {sorted(missing)}")
    return frame.copy()


def build_fundamental_features(decision_times, pair, releases=None,
                               policy_rates=None, calendar=None,
                               *, surprise_lookback_days=365,
                               event_horizon_minutes=240):
    """Build leak-safe macro features aligned to decision_times.

    Releases are only visible at/after their publication timestamp. Surprise
    z-scores use earlier releases of the same indicator only (minimum 8).
    Policy rates are carried forward from their effective timestamps. Calendar
    features use scheduled timestamps but never actual outcomes from the future.
    """
    if pair not in PAIRS:
        raise ValueError("Unsupported pair; expected EURUSD or GBPUSD")
    if surprise_lookback_days <= 0 or event_horizon_minutes <= 0:
        raise ValueError("lookback and event horizon must be positive")
    times = _utc_times(decision_times, "decision_times")
    if times.has_duplicates or not times.is_monotonic_increasing:
        raise ValueError("decision_times must be unique and increasing")
    base, quote = PAIRS[pair]
    out = pd.DataFrame(index=times)
    out.index.name = "timestamp"

    rel = _validate_frame(releases, RELEASE_COLUMNS, "releases")
    for c in ("actual", "consensus"):
        if len(rel):
            rel[c] = pd.to_numeric(rel[c], errors="coerce")
    if len(rel):
        rel["timestamp"] = _utc_times(rel["timestamp"], "release timestamps")
        rel["currency"] = rel["currency"].astype(str).str.upper()
        rel["indicator"] = rel["indicator"].astype(str)
        rel = rel.dropna(subset=["actual", "consensus"])
        rel["surprise"] = rel["actual"] - rel["consensus"]
        rel = rel.sort_values("timestamp", kind="stable")
        rel["surprise_z"] = np.nan
        for _, group in rel.groupby(["currency", "indicator"], sort=False):
            hist = []
            for idx, row in group.iterrows():
                cutoff = row["timestamp"] - pd.Timedelta(days=surprise_lookback_days)
                hist = [(ts, value) for ts, value in hist if ts >= cutoff]
                if len(hist) >= 8:
                    sample = np.asarray([value for _, value in hist[-40:]], dtype=float)
                    sd = float(sample.std(ddof=1))
                    if np.isfinite(sd) and sd > 1e-12:
                        rel.loc[idx, "surprise_z"] = float(
                            np.clip((row["surprise"] - sample.mean()) / sd, -5, 5))
                hist.append((row["timestamp"], float(row["surprise"])))

    for currency, suffix in ((base, "base"), (quote, "quote")):
        subset = rel[rel["currency"] == currency] if len(rel) else rel
        latest_z, latest_age, surprise_30d, release_count, release_available = [], [], [], [], []
        for t in times:
            visible = subset[subset["timestamp"] <= t]
            if visible.empty:
                latest_z.append(0.0); latest_age.append(9999.0)
                surprise_30d.append(0.0); release_count.append(0.0)
                release_available.append(0.0)
                continue
            last = visible.iloc[-1]
            age = max(0.0, (t - last["timestamp"]).total_seconds() / 60)
            recent = visible[visible["timestamp"] >= t - pd.Timedelta(days=30)]
            z = pd.to_numeric(recent["surprise_z"], errors="coerce").dropna()
            latest_z.append(float(last["surprise_z"]) if pd.notna(last["surprise_z"]) else 0.0)
            latest_age.append(age)
            surprise_30d.append(float(z.mean()) if len(z) else 0.0)
            release_count.append(float(len(recent)))
            release_available.append(1.0)
        out[f"macro_{suffix}_latest_surprise_z"] = latest_z
        out[f"macro_{suffix}_minutes_since_release"] = latest_age
        out[f"macro_{suffix}_surprise_mean_30d"] = surprise_30d
        out[f"macro_{suffix}_releases_30d"] = release_count
        out[f"macro_{suffix}_release_data_available"] = release_available

    rates = _validate_frame(policy_rates, RATE_COLUMNS, "policy_rates")
    if len(rates):
        rates["timestamp"] = _utc_times(rates["timestamp"], "policy-rate timestamps")
        rates["currency"] = rates["currency"].astype(str).str.upper()
        rates["policy_rate"] = pd.to_numeric(rates["policy_rate"], errors="coerce")
        if rates["policy_rate"].isna().any():
            raise ValueError("policy_rates contains invalid rates")
        rates = rates.sort_values("timestamp", kind="stable")
    rate_series = {}
    for currency, suffix in ((base, "base"), (quote, "quote")):
        r = rates[rates["currency"] == currency] if len(rates) else rates
        values, ages = [], []
        for t in times:
            visible = r[r["timestamp"] <= t]
            if visible.empty:
                values.append(np.nan); ages.append(999999.0)
            else:
                last = visible.iloc[-1]
                values.append(float(last["policy_rate"]))
                ages.append((t-last["timestamp"]).total_seconds()/86400)
        out[f"macro_{suffix}_policy_rate"] = values
        out[f"macro_{suffix}_rate_age_days"] = ages
        rate_series[suffix] = np.asarray(values, dtype=float)
    out["macro_policy_rate_diff"] = rate_series["base"] - rate_series["quote"]

    events = _validate_frame(calendar, EVENT_COLUMNS, "calendar")
    if len(events):
        events["timestamp"] = _utc_times(events["timestamp"], "calendar timestamps")
        events["currency"] = events["currency"].astype(str).str.upper()
        events["importance"] = pd.to_numeric(events["importance"], errors="coerce")
        if events["importance"].isna().any():
            raise ValueError("calendar importance must be numeric")
        events = events.sort_values("timestamp", kind="stable")
    for currency, suffix in ((base, "base"), (quote, "quote")):
        e = events[(events["currency"] == currency) & (events["importance"] >= 2)] if len(events) else events
        mins, since, recent_flags = [], [], []
        for t in times:
            upcoming = e[e["timestamp"] >= t]
            previous = e[e["timestamp"] <= t]
            if upcoming.empty:
                mins.append(float(event_horizon_minutes + 1))
            else:
                mins.append(float((upcoming.iloc[0]["timestamp"]-t).total_seconds()/60))
            if previous.empty:
                since.append(float(event_horizon_minutes + 1))
                recent_flags.append(0.0)
            else:
                age = max(0.0, (t-previous.iloc[-1]["timestamp"]).total_seconds()/60)
                since.append(age)
                recent_flags.append(float(age <= 60.0))
        out[f"macro_{suffix}_minutes_to_high_impact_event"] = np.clip(
            mins, 0, event_horizon_minutes + 1)
        out[f"macro_{suffix}_minutes_since_high_impact_event"] = np.clip(
            since, 0, event_horizon_minutes + 1)
        out[f"macro_{suffix}_high_impact_event_within_60m_after"] = recent_flags
    out["macro_data_available"] = (
        out[["macro_base_policy_rate", "macro_quote_policy_rate"]].notna().all(axis=1)
    ).astype(float)
    return out.replace([np.inf, -np.inf], np.nan)

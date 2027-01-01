"""Point-in-time macroeconomic intelligence for PHOENIX 3.

Provider-neutral feature construction. Real training requires pre-release consensus
snapshots, actual publication/retrieval times, effective policy-rate timestamps,
and observed calendar snapshots. Legacy timestamp-only rows are supported for
unit tests/backwards compatibility but are explicitly marked non-PIT.
"""
from __future__ import annotations

import re
import numpy as np
import pandas as pd

PAIRS = {"EURUSD": ("EUR", "USD"), "GBPUSD": ("GBP", "USD")}
RELEASE_COLUMNS = {"timestamp", "currency", "indicator", "actual", "consensus"}
RATE_COLUMNS = {"timestamp", "currency", "policy_rate"}
EVENT_COLUMNS = {"timestamp", "currency", "importance"}
CATEGORIES = ("inflation", "labor", "growth", "central_bank", "sentiment", "other")
CATEGORY_PATTERNS = {
    "inflation": r"cpi|hicp|pce|inflation|ppi|price",
    "labor": r"employment|payroll|unemployment|wage|earnings|jobless|claims",
    "growth": r"gdp|retail|industrial|production|sales|trade|output",
    "central_bank": r"rate|fomc|ecb|boe|policy|monetary|minutes",
    "sentiment": r"pmi|confidence|sentiment|ifo|zew|consumer|business",
}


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


def _category(indicator):
    name = str(indicator).lower()
    for category, pattern in CATEGORY_PATTERNS.items():
        if re.search(pattern, name):
            return category
    return "other"


def _optional_utc(frame, column, fallback, name):
    if column in frame:
        values = pd.to_datetime(frame[column], utc=True, errors="coerce")
        if values.isna().any():
            raise ValueError(f"{name}.{column} contains invalid timestamps")
        return values
    return fallback


def _prepare_releases(releases, strict_pit):
    rel = _validate_frame(releases, RELEASE_COLUMNS, "releases")
    if not len(rel):
        rel["actual_available_at"] = pd.Series(dtype="datetime64[ns, UTC]")
        rel["surprise_z"] = pd.Series(dtype=float)
        rel["category"] = pd.Series(dtype=str)
        rel["pit_valid"] = pd.Series(dtype=bool)
        return rel
    rel["timestamp"] = _utc_times(rel["timestamp"], "release timestamps")
    rel["currency"] = rel["currency"].astype(str).str.upper()
    rel["indicator"] = rel["indicator"].astype(str)
    if strict_pit:
        if "point_in_time" not in rel:
            raise ValueError("strict PIT releases require provider point_in_time flags")
        point_in_time = rel["point_in_time"].map(
            lambda value: value is True or str(value).strip().lower() in {"true", "1", "yes"}
        )
        if not point_in_time.all():
            raise ValueError("strict PIT release archive contains revised or non-PIT rows")
    rel["actual"] = pd.to_numeric(rel["actual"], errors="coerce")
    rel["consensus"] = pd.to_numeric(rel["consensus"], errors="coerce")
    if rel[["actual", "consensus"]].isna().any().any():
        raise ValueError("release actual and consensus must be numeric")
    rel["released_at_utc"] = _optional_utc(
        rel, "released_at_utc", rel["timestamp"], "releases"
    )
    rel["consensus_snapshot_at_utc"] = _optional_utc(
        rel, "consensus_snapshot_at_utc", rel["timestamp"], "releases"
    )
    # Historical vendor "retrieved_at" is ingestion time, not when the
    # market first knew the actual. Keep it for provenance, but use the
    # provider's historical first-available timestamp for causal visibility.
    if "retrieved_at_utc" in rel:
        rel["retrieved_at_utc"] = _utc_times(rel["retrieved_at_utc"], "release retrieval timestamps")
    rel["actual_available_at"] = _optional_utc(
        rel, "actual_available_at_utc", rel["released_at_utc"], "releases"
    )
    rel["pit_valid"] = (
        (rel["consensus_snapshot_at_utc"] < rel["released_at_utc"])
        & (rel["actual_available_at"] >= rel["released_at_utc"])
    )
    if strict_pit:
        provenance = {"actual_available_at_utc", "retrieved_at_utc", "provider", "raw_record_hash"}
        missing_provenance = provenance - set(rel.columns)
        if missing_provenance:
            raise ValueError(f"strict PIT releases missing provenance fields: {sorted(missing_provenance)}")
        if rel[["provider", "raw_record_hash"]].isna().any().any() or rel["raw_record_hash"].astype(str).str.len().eq(0).any():
            raise ValueError("strict PIT release provider/hash provenance is incomplete")
    if strict_pit and not rel["pit_valid"].all():
        bad = int((~rel["pit_valid"]).sum())
        raise ValueError(f"strict PIT release archive rejected: {bad} rows lack valid pre-release consensus/actual availability provenance")
    rel["surprise"] = rel["actual"] - rel["consensus"]
    rel["category"] = rel["indicator"].map(_category)
    rel = rel.sort_values("actual_available_at", kind="stable").reset_index(drop=True)
    rel["surprise_z"] = np.nan
    # Each release is standardized only against earlier observations of the
    # same currency/indicator. The current and future surprise never enter.
    for _, group in rel.groupby(["currency", "indicator"], sort=False):
        history = []
        for idx, row in group.iterrows():
            cutoff = row["actual_available_at"] - pd.Timedelta(days=365)
            history = [(ts, value) for ts, value in history if ts >= cutoff]
            if len(history) >= 8:
                sample = np.asarray([v for _, v in history[-40:]], dtype=float)
                sd = float(sample.std(ddof=1))
                if np.isfinite(sd) and sd > 1e-12:
                    rel.loc[idx, "surprise_z"] = float(np.clip(
                        (row["surprise"] - sample.mean()) / sd, -5, 5
                    ))
            history.append((row["actual_available_at"], float(row["surprise"])))
    rel["revision_z"] = np.nan
    if "previous" in rel.columns:
        rel["previous"] = pd.to_numeric(rel["previous"], errors="coerce")
        for _, group in rel.groupby(["currency", "indicator"], sort=False):
            prior_actual = group["actual"].shift(1)
            revisions = group["previous"] - prior_actual
            history = []
            for idx, revision in revisions.items():
                if pd.notna(revision):
                    if len(history) >= 4:
                        sample = np.asarray(history[-20:], dtype=float)
                        sd = float(sample.std(ddof=1)) if len(sample) > 1 else 0.0
                        if np.isfinite(sd) and sd > 1e-12:
                            rel.loc[idx, "revision_z"] = float(np.clip(
                                (float(revision) - sample.mean()) / sd, -5, 5
                            ))
                    history.append(float(revision))
    return rel


def _prepare_rates(policy_rates, strict_pit):
    rates = _validate_frame(policy_rates, RATE_COLUMNS, "policy_rates")
    if not len(rates):
        rates["available_at"] = pd.Series(dtype="datetime64[ns, UTC]")
        return rates
    rates["timestamp"] = _utc_times(rates["timestamp"], "policy-rate timestamps")
    rates["currency"] = rates["currency"].astype(str).str.upper()
    rates["policy_rate"] = pd.to_numeric(rates["policy_rate"], errors="coerce")
    if rates["policy_rate"].isna().any():
        raise ValueError("policy_rates contains invalid rates")
    rates["available_at"] = _optional_utc(
        rates, "available_at_utc", rates["timestamp"], "policy_rates"
    )
    if strict_pit:
        required = {"available_at_utc", "provider", "raw_record_hash"}
        missing = required - set(rates.columns)
        if missing:
            raise ValueError(f"strict PIT policy rates missing provenance fields: {sorted(missing)}")
        provenance = rates[["provider", "raw_record_hash"]]
        if (provenance.isna().any().any()
                or provenance["provider"].astype(str).str.strip().eq("").any()
                or provenance["raw_record_hash"].astype(str).str.strip().eq("").any()):
            raise ValueError("strict PIT policy-rate provenance is incomplete")
        if (rates["available_at"] < rates["timestamp"]).any():
            raise ValueError("strict PIT policy-rate availability predates its effective timestamp")
    return rates.sort_values("available_at", kind="stable")


def _prepare_events(calendar, strict_pit):
    events = _validate_frame(calendar, EVENT_COLUMNS, "calendar")
    if not len(events):
        events["known_at"] = pd.Series(dtype="datetime64[ns, UTC]")
        return events
    events["timestamp"] = _utc_times(events["timestamp"], "calendar timestamps")
    events["currency"] = events["currency"].astype(str).str.upper()
    events["importance"] = pd.to_numeric(events["importance"], errors="coerce")
    if events["importance"].isna().any():
        raise ValueError("calendar importance must be numeric")
    events["known_at"] = _optional_utc(
        events, "observed_at_utc", events["timestamp"] - pd.Timedelta(days=7), "calendar"
    )
    if strict_pit:
        required = {"observed_at_utc", "provider", "raw_record_hash"}
        missing = required - set(events.columns)
        if missing:
            raise ValueError(f"strict PIT calendar missing provenance fields: {sorted(missing)}")
        provenance = events[["provider", "raw_record_hash"]]
        if (provenance.isna().any().any()
                or provenance["provider"].astype(str).str.strip().eq("").any()
                or provenance["raw_record_hash"].astype(str).str.strip().eq("").any()):
            raise ValueError("strict PIT calendar provenance is incomplete")
    if (events["known_at"] > events["timestamp"]).any():
        raise ValueError("calendar snapshot was observed after its scheduled event")
    return events.sort_values("timestamp", kind="stable")


def build_fundamental_features(decision_times, pair, releases=None,
                               policy_rates=None, calendar=None,
                               *, surprise_lookback_days=365,
                               event_horizon_minutes=240,
                               strict_pit=False):
    """Build as-of macro features for each completed M15 decision timestamp.

    Consensus is accepted only when its snapshot predates publication. Actual
    surprises become visible only after release and historical first-seen time;
    later archive ingestion is provenance, not historical market availability.
    Rates are carried forward only after their effective/available timestamps.
    Calendar events are visible only after their observed snapshot timestamp.
    """
    if pair not in PAIRS:
        raise ValueError("Unsupported pair; expected EURUSD or GBPUSD")
    if surprise_lookback_days <= 0 or event_horizon_minutes <= 0:
        raise ValueError("lookback and event horizon must be positive")
    times = _utc_times(decision_times, "decision_times")
    if times.has_duplicates or not times.is_monotonic_increasing:
        raise ValueError("decision_times must be unique and increasing")
    base, quote = PAIRS[pair]
    rel = _prepare_releases(releases, strict_pit)
    rates = _prepare_rates(policy_rates, strict_pit)
    events = _prepare_events(calendar, strict_pit)
    out = pd.DataFrame(index=times)
    out.index.name = "timestamp"

    for currency, suffix in ((base, "base"), (quote, "quote")):
        subset = rel[rel["currency"] == currency] if len(rel) else rel
        available = subset["actual_available_at"].astype("int64").to_numpy() if len(subset) else np.array([], dtype=np.int64)
        ts_ns = times.asi8
        overall_30, overall_90, latest_z, revision_90, age, count_30, count_90, coverage, dispersion = [], [], [], [], [], [], [], [], []
        category_values = {
            category: {metric: [] for metric in (
                "surprise_mean_30d", "surprise_mean_90d", "releases_90d",
                "minutes_since_release", "revision_mean_90d"
            )} for category in CATEGORIES
        }
        for t_ns, t in zip(ts_ns, times):
            end = int(np.searchsorted(available, t_ns, side="right"))
            visible = subset.iloc[:end]
            if visible.empty:
                overall_30.append(0.0); overall_90.append(0.0); latest_z.append(0.0); revision_90.append(0.0); age.append(999999.0)
                count_30.append(0.0); count_90.append(0.0); coverage.append(0.0); dispersion.append(0.0)
            else:
                recent30 = visible[visible["actual_available_at"] >= t - pd.Timedelta(days=30)]
                recent90 = visible[visible["actual_available_at"] >= t - pd.Timedelta(days=90)]
                z30 = recent30["surprise_z"].dropna()
                z90 = recent90["surprise_z"].dropna()
                overall_30.append(float(z30.mean()) if len(z30) else 0.0)
                overall_90.append(float(z90.mean()) if len(z90) else 0.0)
                last_z = visible.iloc[-1]["surprise_z"]
                latest_z.append(float(last_z) if pd.notna(last_z) else 0.0)
                revision_values = recent90["revision_z"].dropna()
                revision_90.append(float(revision_values.mean()) if len(revision_values) else 0.0)
                age.append(max(0.0, (t - visible.iloc[-1]["actual_available_at"]).total_seconds()/60))
                count_30.append(float(len(recent30))); count_90.append(float(len(recent90)))
                coverage.append(float(visible["pit_valid"].mean()))
                dispersion.append(float(z90.std(ddof=1)) if len(z90) > 1 else 0.0)
            for category in CATEGORIES:
                col = f"macro_{suffix}_{category}"
                if end == 0:
                    values = (0.0, 0.0, 0.0, 999999.0, 0.0)
                else:
                    cat = visible[visible["category"] == category]
                    r30 = cat[cat["actual_available_at"] >= t - pd.Timedelta(days=30)]
                    r90 = cat[cat["actual_available_at"] >= t - pd.Timedelta(days=90)]
                    z30 = r30["surprise_z"].dropna()
                    z90 = r90["surprise_z"].dropna()
                    last = cat.iloc[-1] if len(cat) else None
                    revision_values = r90["revision_z"].dropna()
                    values = (
                        float(z30.mean()) if len(z30) else 0.0,
                        float(z90.mean()) if len(z90) else 0.0,
                        float(len(r90)),
                        max(0.0, (t-last["actual_available_at"]).total_seconds()/60) if last is not None else 999999.0,
                        float(revision_values.mean()) if len(revision_values) else 0.0,
                    )
                for metric, value in zip(("surprise_mean_30d", "surprise_mean_90d", "releases_90d", "minutes_since_release", "revision_mean_90d"), values):
                    category_values[category][metric].append(value)
        for category, metrics in category_values.items():
            for metric, values in metrics.items():
                out[f"macro_{suffix}_{category}_{metric}"] = values
        out[f"macro_{suffix}_latest_surprise_z"] = latest_z
        out[f"macro_{suffix}_surprise_mean_30d"] = overall_30
        out[f"macro_{suffix}_surprise_mean_90d"] = overall_90
        out[f"macro_{suffix}_revision_mean_90d"] = revision_90
        out[f"macro_{suffix}_minutes_since_release"] = age
        out[f"macro_{suffix}_releases_30d"] = count_30
        out[f"macro_{suffix}_releases_90d"] = count_90
        out[f"macro_{suffix}_pit_coverage"] = coverage
        out[f"macro_{suffix}_surprise_dispersion_90d"] = dispersion
        out[f"macro_{suffix}_release_data_available"] = (np.asarray(count_90) > 0).astype(float)

    # Compact the frame between feature families to avoid fragmented inserts.
    out = out.copy()

    # Currency-relative macro impulse: positive means the base currency's
    # recent release surprises have been stronger than the quote currency's.
    for category in CATEGORIES:
        b = out[f"macro_base_{category}_surprise_mean_30d"]
        q = out[f"macro_quote_{category}_surprise_mean_30d"]
        out[f"macro_relative_{category}_surprise_30d"] = b - q
    out["macro_relative_surprise_30d"] = out["macro_base_surprise_mean_30d"] - out["macro_quote_surprise_mean_30d"]
    out["macro_relative_surprise_90d"] = out["macro_base_surprise_mean_90d"] - out["macro_quote_surprise_mean_90d"]
    out["macro_relative_revision_90d"] = out["macro_base_revision_mean_90d"] - out["macro_quote_revision_mean_90d"]
    out["macro_relative_release_count_90d"] = out["macro_base_releases_90d"] - out["macro_quote_releases_90d"]

    out = out.copy()

    # Monetary-policy stance and rate momentum, with strict as-of availability.
    rate_values = {}
    for currency, suffix in ((base, "base"), (quote, "quote")):
        r = rates[rates["currency"] == currency] if len(rates) else rates
        r_ns = r["available_at"].astype("int64").to_numpy() if len(r) else np.array([], dtype=np.int64)
        current, age_days, change90, change180 = [], [], [], []
        for t_ns, t in zip(times.asi8, times):
            end = int(np.searchsorted(r_ns, t_ns, side="right"))
            visible = r.iloc[:end]
            if visible.empty:
                current.append(np.nan); age_days.append(999999.0); change90.append(np.nan); change180.append(np.nan)
            else:
                last = visible.iloc[-1]
                current.append(float(last["policy_rate"]))
                age_days.append(max(0.0, (t-last["available_at"]).total_seconds()/86400))
                def prior_rate(days):
                    prior = visible[visible["available_at"] <= t-pd.Timedelta(days=days)]
                    return float(prior.iloc[-1]["policy_rate"]) if len(prior) else np.nan
                p90, p180 = prior_rate(90), prior_rate(180)
                change90.append(float(last["policy_rate"]-p90) if np.isfinite(p90) else np.nan)
                change180.append(float(last["policy_rate"]-p180) if np.isfinite(p180) else np.nan)
        out[f"macro_{suffix}_policy_rate"] = current
        out[f"macro_{suffix}_rate_age_days"] = age_days
        out[f"macro_{suffix}_policy_change_90d"] = change90
        out[f"macro_{suffix}_policy_change_180d"] = change180
        rate_values[suffix] = np.asarray(current, dtype=float)
    out["macro_policy_rate_diff"] = rate_values["base"] - rate_values["quote"]
    out["macro_base_minus_quote_policy_change_90d"] = out["macro_base_policy_change_90d"] - out["macro_quote_policy_change_90d"]

    out = out.copy()

    # Calendar features are only allowed for events already observed by the
    # decision time. A future event row with no observation snapshot is not used
    # in strict mode.
    for currency, suffix in ((base, "base"), (quote, "quote")):
        e = events[(events["currency"] == currency) & (events["importance"] >= 2)] if len(events) else events
        mins, since, count6, count24, post60 = [], [], [], [], []
        for t in times:
            known = e[e["known_at"] <= t]
            upcoming = known[known["timestamp"] >= t]
            previous = known[known["timestamp"] <= t]
            mins.append(float((upcoming.iloc[0]["timestamp"]-t).total_seconds()/60) if len(upcoming) else float(event_horizon_minutes+1))
            since.append(float((t-previous.iloc[-1]["timestamp"]).total_seconds()/60) if len(previous) else float(event_horizon_minutes+1))
            if len(upcoming):
                event_deltas = upcoming["timestamp"] - t
                count6.append(float((event_deltas <= pd.Timedelta(hours=6)).sum()))
                count24.append(float((event_deltas <= pd.Timedelta(hours=24)).sum()))
            else:
                count6.append(0.0)
                count24.append(0.0)
            post60.append(float(bool(len(previous) and (t-previous.iloc[-1]["timestamp"]) <= pd.Timedelta(minutes=60))))
        out[f"macro_{suffix}_minutes_to_high_impact_event"] = np.clip(mins, 0, event_horizon_minutes+1)
        out[f"macro_{suffix}_minutes_since_high_impact_event"] = np.clip(since, 0, event_horizon_minutes+1)
        out[f"macro_{suffix}_high_impact_events_next_6h"] = count6
        out[f"macro_{suffix}_high_impact_events_next_24h"] = count24
        out[f"macro_{suffix}_high_impact_event_within_60m_after"] = post60

    out["macro_release_data_available"] = (
        (out["macro_base_release_data_available"] > 0)
        & (out["macro_quote_release_data_available"] > 0)
    ).astype(float)
    out["macro_policy_data_available"] = out[["macro_base_policy_rate", "macro_quote_policy_rate"]].notna().all(axis=1).astype(float)
    out["macro_calendar_data_available"] = (
        (out["macro_base_high_impact_events_next_24h"] + out["macro_quote_high_impact_events_next_24h"]) >= 0
    ).astype(float) * float(len(events) > 0)
    out["macro_pit_provenance_complete"] = float(
        (not len(rel) or bool(rel["pit_valid"].all()))
        and (not len(rates) or "available_at_utc" in rates)
        and (not len(events) or "observed_at_utc" in events)
    )
    out["macro_data_coverage"] = out[[
        "macro_release_data_available", "macro_policy_data_available",
        "macro_calendar_data_available"
    ]].mean(axis=1)
    return out.replace([np.inf, -np.inf], np.nan)

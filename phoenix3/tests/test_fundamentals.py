import pandas as pd
import pytest

from phoenix3.fundamentals import build_fundamental_features


def test_macro_features_are_point_in_time_and_pair_relative():
    decisions = pd.to_datetime([
        "2025-01-01T12:00:00Z", "2025-01-02T12:00:00Z",
        "2025-01-03T12:00:00Z",
    ])
    releases = pd.DataFrame([
        {"timestamp": f"2024-12-{d:02d}T12:00:00Z", "currency": "USD",
         "indicator": "CPI", "actual": 100 + d, "consensus": 100}
        for d in range(1, 10)
    ] + [
        {"timestamp": "2025-01-02T13:00:00Z", "currency": "USD",
         "indicator": "CPI", "actual": 120, "consensus": 110},
    ])
    rates = pd.DataFrame([
        {"timestamp": "2024-12-01T00:00:00Z", "currency": "EUR", "policy_rate": 3.0},
        {"timestamp": "2024-12-01T00:00:00Z", "currency": "USD", "policy_rate": 4.5},
        {"timestamp": "2025-01-02T13:00:00Z", "currency": "USD", "policy_rate": 4.75},
    ])
    calendar = pd.DataFrame([
        {"timestamp": "2025-01-02T14:00:00Z", "currency": "USD", "importance": 3},
        {"timestamp": "2025-01-03T14:00:00Z", "currency": "EUR", "importance": 3},
    ])
    result = build_fundamental_features(
        decisions, "EURUSD", releases, rates, calendar
    )
    # The 13:00 USD release/rate is not visible at 12:00 on Jan 2.
    assert result.iloc[1]["macro_quote_policy_rate"] == 4.5
    assert result.iloc[2]["macro_quote_policy_rate"] == 4.75
    assert result.iloc[1]["macro_quote_minutes_to_high_impact_event"] == 120
    assert result.iloc[2]["macro_quote_minutes_to_high_impact_event"] == 241
    assert result.iloc[0]["macro_policy_rate_diff"] == -1.5


def test_release_surprise_is_not_scored_using_its_own_or_future_history():
    decisions = pd.to_datetime(["2025-01-09T13:00:00Z", "2025-01-10T13:00:00Z"])
    rows = [
        {"timestamp": f"2025-01-{d:02d}T12:00:00Z", "currency": "EUR",
         "indicator": "PMI", "actual": float(d), "consensus": 0.0}
        for d in range(1, 10)
    ]
    rows.append({"timestamp": "2025-01-10T12:00:00Z", "currency": "EUR",
                 "indicator": "PMI", "actual": 1000.0, "consensus": 0.0})
    result = build_fundamental_features(decisions, "EURUSD",
                                        releases=pd.DataFrame(rows))
    # Jan 9 release has only eight prior observations, so its z-score exists.
    # Jan 10's extreme surprise is not visible to the Jan 9 decision.
    assert result.iloc[0]["macro_base_latest_surprise_z"] > 0.0
    assert result.iloc[1]["macro_base_latest_surprise_z"] == 5.0


def test_rejects_unknown_pair_and_unsorted_decision_times():
    with pytest.raises(ValueError):
        build_fundamental_features(pd.to_datetime(["2025-01-01T00:00:00Z"]), "USDJPY")
    with pytest.raises(ValueError):
        build_fundamental_features(pd.to_datetime([
            "2025-01-02T00:00:00Z", "2025-01-01T00:00:00Z"
        ]), "EURUSD")



def test_surprise_lookback_excludes_stale_history_and_flags_missing_data():
    decisions = pd.to_datetime(["2025-01-10T13:00:00Z"])
    rows = [
        {"timestamp": f"2023-01-{d:02d}T12:00:00Z", "currency": "EUR",
         "indicator": "PMI", "actual": float(d), "consensus": 0.0}
        for d in range(1, 10)
    ]
    rows.append({"timestamp": "2025-01-10T12:00:00Z", "currency": "EUR",
                 "indicator": "PMI", "actual": 1000.0, "consensus": 0.0})
    result = build_fundamental_features(
        decisions, "EURUSD", releases=pd.DataFrame(rows),
        surprise_lookback_days=365,
    )
    assert result.iloc[0]["macro_base_latest_surprise_z"] == 0.0
    assert result.iloc[0]["macro_base_release_data_available"] == 1.0
    assert result.iloc[0]["macro_quote_release_data_available"] == 0.0



def test_high_impact_event_features_track_pre_and_post_event_windows():
    decisions = pd.to_datetime([
        "2025-01-02T12:00:00Z",
        "2025-01-02T14:30:00Z",
        "2025-01-02T15:30:00Z",
    ])
    calendar = pd.DataFrame([
        {"timestamp": "2025-01-02T14:00:00Z", "currency": "USD", "importance": 3},
        {"timestamp": "2025-01-02T14:30:00Z", "currency": "EUR", "importance": 1},
    ])
    result = build_fundamental_features(
        decisions, "EURUSD", calendar=calendar, event_horizon_minutes=240
    )
    assert result.iloc[0]["macro_quote_minutes_to_high_impact_event"] == 120.0
    assert result.iloc[1]["macro_quote_minutes_since_high_impact_event"] == 30.0
    assert result.iloc[1]["macro_quote_high_impact_event_within_60m_after"] == 1.0
    assert result.iloc[2]["macro_quote_minutes_since_high_impact_event"] == 90.0
    assert result.iloc[2]["macro_quote_high_impact_event_within_60m_after"] == 0.0
    # The low-importance EUR event must not trigger a high-impact warning.
    assert result.iloc[0]["macro_base_high_impact_event_within_60m_after"] == 0.0


def test_strict_pit_requires_pre_release_consensus_and_retrieval_provenance():
    decisions = pd.to_datetime(["2025-02-01T12:00:00Z"])
    releases = pd.DataFrame([{
        "timestamp": "2025-02-01T10:00:00Z", "released_at_utc": "2025-02-01T10:00:00Z",
        "actual_available_at_utc": "2025-02-01T10:00:00Z",
        "consensus_snapshot_at_utc": "2025-02-01T09:00:00Z",
        "retrieved_at_utc": "2027-01-01T00:00:00Z",
        "currency": "USD", "indicator": "CPI", "actual": 3.1, "consensus": 3.0,
        "point_in_time": True, "provider": "fixture", "raw_record_hash": "release-hash",
    }])
    rates = pd.DataFrame([{
        "timestamp": "2025-01-01T00:00:00Z", "available_at_utc": "2025-01-01T00:01:00Z",
        "currency": "USD", "policy_rate": 4.5, "provider": "fixture", "raw_record_hash": "rate-hash",
    }])
    events = pd.DataFrame([{
        "timestamp": "2025-02-02T10:00:00Z", "observed_at_utc": "2025-01-30T10:00:00Z",
        "currency": "USD", "importance": 3, "provider": "fixture", "raw_record_hash": "event-hash",
    }])
    result = build_fundamental_features(
        decisions, "EURUSD", releases, rates, events, strict_pit=True
    )
    assert result.iloc[0]["macro_pit_provenance_complete"] == 1.0
    assert result.iloc[0]["macro_quote_inflation_releases_90d"] == 1.0
    assert result.iloc[0]["macro_quote_minutes_to_high_impact_event"] == 241.0

    late_consensus = releases.copy()
    late_consensus["consensus_snapshot_at_utc"] = "2025-02-01T10:01:00Z"
    with pytest.raises(ValueError, match="strict PIT"):
        build_fundamental_features(
            decisions, "EURUSD", late_consensus, rates, events, strict_pit=True
        )


def test_macro_category_and_relative_surprise_features_are_causal():
    decisions = pd.to_datetime([
        "2025-01-01T12:00:00Z", "2025-01-02T12:00:00Z",
        "2025-01-03T12:00:00Z",
    ])
    rows = []
    for day in range(1, 10):
        rows.append({
            "timestamp": f"2024-12-{day:02d}T12:00:00Z",
            "currency": "EUR", "indicator": "CPI inflation",
            "actual": float(day), "consensus": 0.0,
        })
    rows.append({
        "timestamp": "2025-01-02T13:00:00Z",
        "currency": "EUR", "indicator": "CPI inflation",
        "actual": 1000.0, "consensus": 0.0,
    })
    result = build_fundamental_features(
        decisions, "EURUSD", releases=pd.DataFrame(rows)
    )
    assert result.iloc[1]["macro_base_inflation_releases_90d"] == 9.0
    assert result.iloc[1]["macro_base_inflation_surprise_mean_30d"] > 0.0
    assert result.iloc[1]["macro_relative_inflation_surprise_30d"] == result.iloc[1]["macro_base_inflation_surprise_mean_30d"]
    # The Jan 2 13:00 release is not visible at the Jan 2 12:00 decision.
    assert result.iloc[1]["macro_base_inflation_releases_90d"] == 9.0
    assert result.iloc[2]["macro_base_inflation_releases_90d"] == 10.0


def test_macro_revision_features_are_standardized_only_from_prior_revisions():
    decisions = pd.to_datetime(["2025-01-12T13:00:00Z"])
    rows = []
    actuals = [10, 11, 12, 13, 14, 15, 16, 17, 18, 19]
    previous = [None, 10, 11, 12.1, 13, 14.2, 15, 16.1, 17, 25]
    for day, (actual, prior) in enumerate(zip(actuals, previous), start=1):
        rows.append({
            "timestamp": f"2025-01-{day:02d}T12:00:00Z",
            "currency": "USD", "indicator": "CPI inflation",
            "actual": float(actual), "consensus": float(actual - 0.1),
            "previous": prior,
        })
    result = build_fundamental_features(
        decisions, "EURUSD", releases=pd.DataFrame(rows)
    )
    assert "macro_quote_inflation_revision_mean_90d" in result
    assert result.iloc[0]["macro_quote_inflation_revision_mean_90d"] > 0.0

def test_strict_pit_rejects_blank_rate_and_calendar_provenance():
    decisions = pd.to_datetime(["2025-02-01T12:00:00Z"])
    releases = pd.DataFrame([{
        "timestamp": "2025-02-01T10:00:00Z", "released_at_utc": "2025-02-01T10:00:00Z",
        "actual_available_at_utc": "2025-02-01T10:00:00Z",
        "consensus_snapshot_at_utc": "2025-02-01T09:00:00Z",
        "retrieved_at_utc": "2025-02-02T00:00:00Z", "point_in_time": True,
        "currency": "USD", "indicator": "CPI", "actual": 3.0, "consensus": 2.9,
        "provider": "fixture", "raw_record_hash": "release-hash",
    }])
    rates = pd.DataFrame([{
        "timestamp": "2025-01-01T00:00:00Z", "available_at_utc": "2025-01-01T00:00:00Z",
        "currency": "USD", "policy_rate": 4.5, "provider": "fixture",
        "raw_record_hash": "rate-hash",
    }])
    events = pd.DataFrame([{
        "timestamp": "2025-02-01T14:00:00Z", "observed_at_utc": "2025-01-30T00:00:00Z",
        "currency": "USD", "importance": 3, "provider": "fixture",
        "raw_record_hash": "event-hash",
    }])
    for frame, column in ((rates, "provider"), (events, "raw_record_hash")):
        bad = frame.copy()
        bad.loc[0, column] = " "
        args = (decisions, "EURUSD", releases,
                bad if frame is rates else rates,
                bad if frame is events else events)
        with pytest.raises(ValueError, match="provenance"):
            build_fundamental_features(*args, strict_pit=True)


def test_strict_pit_rejects_policy_rate_available_before_effective_time():
    decisions = pd.to_datetime(["2025-02-01T12:00:00Z"])
    rates = pd.DataFrame([{
        "timestamp": "2025-01-02T00:00:00Z", "available_at_utc": "2025-01-01T00:00:00Z",
        "currency": "USD", "policy_rate": 4.5, "provider": "fixture",
        "raw_record_hash": "rate-hash",
    }])
    with pytest.raises(ValueError, match="predates"):
        build_fundamental_features(decisions, "EURUSD", policy_rates=rates, strict_pit=True)


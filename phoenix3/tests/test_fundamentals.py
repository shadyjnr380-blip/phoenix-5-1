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

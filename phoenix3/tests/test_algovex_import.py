import pandas as pd

from phoenix3.algovex_import import (
    _normalise_calendar,
    _normalise_policy_rates,
    _normalise_releases,
)


def test_algovex_releases_keep_only_point_in_time_first_prints_and_hash_raw_rows():
    rows = [
        {
            "id": 1, "indicator": "us-cpi-mom", "country": "US",
            "scheduled_at": "2025-01-10T13:30:00Z",
            "first_seen_at": "2025-01-10T13:30:20Z",
            "actual": 0.3, "consensus": 0.2, "previous": 0.1,
            "previous_revised": 0.15, "point_in_time": True,
            "history_source": "live",
        },
        {
            "id": 2, "indicator": "us-cpi-mom", "country": "US",
            "scheduled_at": "2025-02-10T13:30:00Z",
            "first_seen_at": "2025-02-10T13:30:20Z",
            "actual": 0.4, "consensus": 0.2, "point_in_time": False,
            "history_source": "revised",
        },
    ]
    frame, rejected = _normalise_releases(rows, "2027-01-01T00:00:00Z")
    assert len(frame) == 1
    assert frame.iloc[0]["currency"] == "USD"
    assert frame.iloc[0]["actual_available_at_utc"] == "2025-01-10T13:30:20+00:00"
    assert frame.iloc[0]["consensus_snapshot_at_utc"] == "2025-01-10T13:20:00+00:00"
    assert frame.iloc[0]["previous"] == 0.15
    assert bool(frame.iloc[0]["point_in_time"]) is True
    assert len(frame.iloc[0]["raw_record_hash"]) == 64
    assert rejected["not_point_in_time"] == 1


def test_algovex_calendar_and_policy_rate_normalization_preserve_asof_times():
    calendar = _normalise_calendar([
        {
            "scheduled_at": "2025-01-10T13:30:00Z",
            "first_seen_at": "2025-01-03T10:00:00Z",
            "country": "GB", "importance": 3,
        },
        {
            "scheduled_at": "2025-01-11T13:30:00Z",
            "first_seen_at": "2025-01-12T10:00:00Z",
            "country": "US", "importance": 3,
        },
    ])
    assert len(calendar) == 1
    assert calendar.iloc[0]["currency"] == "GBP"
    assert calendar.iloc[0]["observed_at_utc"] == "2025-01-03T10:00:00+00:00"

    rates = _normalise_policy_rates([
        {"country": "EZ", "date": "2024-06-06", "rate": "4.25%", "available_at": "2024-06-06T12:15:00Z"},
    ])
    assert len(rates) == 1
    assert rates.iloc[0]["currency"] == "EUR"
    assert rates.iloc[0]["policy_rate"] == 4.25
    assert rates.iloc[0]["available_at_utc"] == "2024-06-06T12:15:00+00:00"

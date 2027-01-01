import pandas as pd
import pytest

from phoenix3.train_duka import load_macro_archive


def _write_archive(root, invalid_pit=False):
    releases = []
    rates = []
    calendar = []
    for currency in ("EUR", "USD"):
        for i in range(30):
            day = pd.Timestamp("2025-01-01T12:00:00Z") + pd.Timedelta(days=i * 7)
            releases.append({
                "timestamp": day.isoformat(),
                "released_at_utc": day.isoformat(),
                "actual_available_at_utc": (day + pd.Timedelta(seconds=20)).isoformat(),
                "consensus_snapshot_at_utc": (day - pd.Timedelta(minutes=10)).isoformat(),
                "retrieved_at_utc": "2027-01-01T00:00:00Z",
                "currency": currency, "indicator": "CPI inflation",
                "actual": 2.1, "consensus": 2.0,
                "point_in_time": not (invalid_pit and currency == "USD" and i == 0),
                "provider": "fixture", "raw_record_hash": f"release-{currency}-{i}",
            })
        for i, day in enumerate(("2024-01-01T00:00:00Z", "2024-08-01T00:00:00Z")):
            rates.append({
                "timestamp": day, "available_at_utc": day,
                "currency": currency, "policy_rate": 3.0 + i,
                "provider": "fixture", "raw_record_hash": f"rate-{currency}-{i}",
            })
        for i in range(10):
            day = pd.Timestamp("2025-01-01T12:00:00Z") + pd.Timedelta(days=i * 14)
            calendar.append({
                "timestamp": (day + pd.Timedelta(days=7)).isoformat(),
                "observed_at_utc": day.isoformat(),
                "currency": currency, "importance": 3,
                "provider": "fixture", "raw_record_hash": f"event-{currency}-{i}",
            })
    pd.DataFrame(releases).to_csv(root / "EURUSD_releases.csv", index=False)
    pd.DataFrame(rates).to_csv(root / "EURUSD_policy_rates.csv", index=False)
    pd.DataFrame(calendar).to_csv(root / "EURUSD_calendar.csv", index=False)


def test_macro_archive_admission_checks_pit_coverage_and_hashes(tmp_path):
    _write_archive(tmp_path)
    frames, hashes = load_macro_archive(tmp_path, "EURUSD")
    assert set(frames) == {"releases", "policy_rates", "calendar"}
    assert set(hashes) == {"releases", "policy_rates", "calendar"}
    assert all(len(value) == 64 for value in hashes.values())


def test_macro_archive_rejects_any_non_pit_release(tmp_path):
    _write_archive(tmp_path, invalid_pit=True)
    with pytest.raises(ValueError, match="revised/non-PIT"):
        load_macro_archive(tmp_path, "EURUSD")

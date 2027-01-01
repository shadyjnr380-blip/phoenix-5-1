import numpy as np
import pandas as pd
import pytest

from phoenix3.macro_research import (
    audit_point_in_time_releases,
    compare_macro_ablation,
)


def test_pit_audit_rejects_consensus_snapshots_after_release_or_decision():
    rows = pd.DataFrame([
        {
            "currency": "USD", "indicator": "CPI",
            "scheduled_at_utc": "2025-01-02T13:30:00Z",
            "released_at_utc": "2025-01-02T13:30:00Z",
            "actual_available_at_utc": "2025-01-02T13:30:00Z",
            "consensus": 2.5, "actual": 2.6,
            "consensus_snapshot_at_utc": "2025-01-02T13:00:00Z",
            "retrieved_at_utc": "2027-01-01T00:00:00Z",
            "decision_at_utc": "2025-01-02T13:15:00Z",
            "provider": "fixture", "raw_record_hash": "good",
        },
        {
            "currency": "EUR", "indicator": "HICP",
            "scheduled_at_utc": "2025-01-02T10:00:00Z",
            "released_at_utc": "2025-01-02T10:00:00Z",
            "actual_available_at_utc": "2025-01-02T10:00:00Z",
            "consensus": 2.1, "actual": 2.3,
            "consensus_snapshot_at_utc": "2025-01-02T10:01:00Z",
            "retrieved_at_utc": "2027-01-01T00:00:00Z",
            "decision_at_utc": "2025-01-02T09:55:00Z",
            "provider": "fixture", "raw_record_hash": "late",
        },
    ])
    result = audit_point_in_time_releases(rows)
    assert result["pit_valid_rows"] == 1
    assert result["pit_invalid_rows"] == 1
    assert result["valid_mask"] == [True, False]
    assert result["actual_valid_mask"] == [False, False]
    assert result["actual_unavailable_rows"] == 1


def test_pit_audit_requires_provider_lineage_and_valid_timestamps():
    frame = pd.DataFrame([{
        "currency": "USD", "indicator": "CPI",
        "scheduled_at_utc": "bad", "released_at_utc": None, "actual_available_at_utc": None,
        "consensus": 2.5, "actual": None, "consensus_snapshot_at_utc": "bad",
        "retrieved_at_utc": "bad", "decision_at_utc": "bad",
        "provider": "fixture", "raw_record_hash": "hash",
    }])
    with pytest.raises(ValueError):
        audit_point_in_time_releases(frame)


def test_matched_macro_ablation_uses_same_forward_folds_and_three_feature_sets():
    n = 1200
    index = pd.date_range("2023-01-01", periods=n, freq="15min", tz="UTC")
    rng = np.random.default_rng(41)
    technical = pd.DataFrame({
        "trend": rng.normal(size=n),
        "volatility": rng.normal(size=n),
    }, index=index)
    macro = pd.DataFrame({
        "surprise": rng.normal(size=n),
        "event_risk": rng.integers(0, 2, size=n).astype(float),
    }, index=index)
    latent = technical["trend"].to_numpy() * 0.5 + macro["surprise"].to_numpy() * 0.1
    labels = pd.Series(np.where(latent > 0.35, 1, np.where(latent < -0.35, -1, 0)),
                       index=index)
    report = compare_macro_ablation(
        technical, macro, labels, folds=3, min_train_rows=250
    )
    assert set(report["comparisons"]) == {
        "technical_only", "macro_only", "technical_plus_macro"
    }
    assert all(len(v["folds"]) == 3 for v in report["comparisons"].values())
    assert report["purge_bars"] == 2
    for comparison in report["comparisons"].values():
        for fold in comparison["folds"]:
            assert pd.Timestamp(fold["train_end"]) <= pd.Timestamp(fold["test_start"]) - pd.Timedelta(minutes=30)
    assert report["locked_test"] is False
    assert report["model_promotion_allowed"] is False


def test_matched_macro_ablation_rejects_misaligned_or_naive_indexes():
    index = pd.date_range("2023-01-01", periods=500, freq="15min", tz="UTC")
    technical = pd.DataFrame({"x": np.arange(500)}, index=index)
    macro = pd.DataFrame({"m": np.arange(500)}, index=index[::-1])
    labels = pd.Series(np.where(np.arange(500) % 2, 1, -1), index=index)
    with pytest.raises(ValueError):
        compare_macro_ablation(technical, macro, labels, min_train_rows=100)

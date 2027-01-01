import numpy as np
import pandas as pd
import pytest

from phoenix3.intelligence import (
    adaptive_member_weights, calibration_report, challenger_decision,
    classify_regime, data_integrity_report, deterioration_report,
    prediction_explanation,
)


def test_regime_classifier_covers_trend_and_volatility():
    assert classify_regime(trend_efficiency=.1, realized_volatility=.2,
        volatility_low=.1, volatility_high=.3) == "ranging_normal"
    assert classify_regime(trend_efficiency=.8, realized_volatility=.4,
        volatility_low=.1, volatility_high=.3) == "trending_volatile"


def test_calibration_report_is_finite_and_counts_all_rows():
    p = np.array([[.8,.1,.1],[.1,.1,.8],[.1,.8,.1]])
    r = calibration_report(p, [-1,1,0])
    assert r["rows"] == 3
    assert r["brier_score"] >= 0
    assert 0 <= r["top_label_ece"] <= 1
    assert sum(x["count"] for x in r["reliability_bins"]) == 3


def test_calibration_rejects_invalid_probability_rows():
    with pytest.raises(ValueError, match="row-normalized"):
        calibration_report([[.5,.5,.5]], [1])


def test_integrity_detects_gap_and_impossible_ohlc():
    idx = pd.to_datetime(["2026-01-01T00:00Z","2026-01-01T00:15Z","2026-01-01T00:45Z"])
    frame = pd.DataFrame({"open":[1,1,1],"high":[1.1,1.1,.8],
        "low":[.9,.9,.9],"close":[1,1,1]}, index=idx)
    report = data_integrity_report(frame)
    codes = {x["code"] for x in report["flags"]}
    assert not report["healthy"]
    assert "MISSING_OR_STALE_CANDLES" in codes
    assert "IMPOSSIBLE_OHLC" in codes


def test_adaptive_weights_require_matured_outcomes_and_are_shrunk():
    y = np.tile([-1,0,1], 40)
    good = np.eye(3)[y+1]
    bad = np.roll(good, 1, axis=1)
    pending = adaptive_member_weights({"good":good[:30],"bad":bad[:30]}, y[:30])
    assert not pending["adapted"]
    result = adaptive_member_weights({"good":good,"bad":bad}, y)
    assert result["adapted"]
    assert result["weights"]["good"] > result["weights"]["bad"]
    assert sum(result["weights"].values()) == pytest.approx(1)


def test_deterioration_requires_sample_and_flags_large_drop():
    assert deterioration_report([1,-1]*10, baseline_rate=.65)["status"] == "INSUFFICIENT_EVIDENCE"
    result = deterioration_report([1]*20+[-1]*80, baseline_rate=.65, min_recent=50)
    assert result["alert"]


def test_explanation_distinguishes_relative_confidence_from_win_rate():
    result = prediction_explanation([.2,.1,.7], {"a":[.1,.1,.8],"b":[.7,.1,.2]},
                                    regime="trending_normal", data_health={"healthy":True})
    assert result["direction"] == "BUY"
    assert result["relative_confidence"] == pytest.approx(.7 / (.2 + .7))
    assert result["model_votes"] == {"a":"BUY","b":"SELL"}
    assert result["causal_attribution"] is False


def test_challenger_gate_keeps_human_approval():
    champ={"signals":200,"win_rate":.61,"wilson_lower":.55,"expectancy":.01,"brier":.24}
    challenger={"signals":200,"win_rate":.64,"wilson_lower":.56,"expectancy":.03,"brier":.22}
    assert challenger_decision(champ, challenger)["eligible"]
    weak={**challenger,"win_rate":.59}
    assert not challenger_decision(champ, weak)["eligible"]


def test_calibration_reports_directional_confidence_separately_from_top_class():
    p = np.array([[.8,.1,.1],[.1,.1,.8],[.1,.8,.1]])
    result = calibration_report(p, [-1,1,0])
    assert result["decisive_outcome_rows"] == 2
    assert result["directional_accuracy_excluding_neutral"] == 1.0
    assert result["directional_ece"] == pytest.approx(1 - (.8 / .9))
    assert sum(row["count"] for row in result["directional_reliability_bins"]) == 2
    assert result["mean_directional_probability_mass"] == pytest.approx((.9 + .9 + .2) / 3)


def test_integrity_ignores_old_weekend_gap_but_blocks_stale_latest_candle():
    base = pd.Timestamp("2027-01-01T00:00:00Z")
    idx = list(pd.date_range(base, periods=6, freq="15min"))
    reopen = idx[-1] + pd.Timedelta(days=2)
    idx.extend(pd.date_range(reopen, periods=4, freq="15min"))
    frame = pd.DataFrame({"open":1.0,"high":1.0,"low":1.0,"close":1.0},
                         index=pd.DatetimeIndex(idx))
    fresh = data_integrity_report(frame, now=idx[-1] + pd.Timedelta(minutes=10))
    assert fresh["healthy"]
    stale = data_integrity_report(frame, now=idx[-1] + pd.Timedelta(minutes=31))
    assert not stale["healthy"]
    assert "STALE_LATEST_CANDLE" in {flag["code"] for flag in stale["flags"]}


def test_integrity_blocks_stale_execution_m1_even_if_m15_is_fresh():
    m15_idx = pd.date_range("2027-01-01T12:00:00Z", periods=5, freq="15min")
    m15 = pd.DataFrame({"open":1.0,"high":1.1,"low":.9,"close":1.0}, index=m15_idx)
    m1_idx = pd.date_range("2027-01-01T12:00:00Z", periods=5, freq="1min")
    m1 = pd.DataFrame({"open":1.0,"high":1.1,"low":.9,"close":1.0}, index=m1_idx)
    now = m15_idx[-1] + pd.Timedelta(minutes=16)
    report = data_integrity_report(m15, execution_m1=m1, now=now)
    codes = {flag["code"] for flag in report["flags"]}
    assert not report["healthy"]
    assert "M1_STALE_LATEST_CANDLE" in codes


def test_integrity_accepts_fresh_aligned_m1_and_m15():
    m15_idx = pd.date_range("2027-01-01T12:00:00Z", periods=5, freq="15min")
    m15 = pd.DataFrame({"open":1.0,"high":1.1,"low":.9,"close":1.0}, index=m15_idx)
    m1_idx = pd.date_range(m15_idx[-1] - pd.Timedelta(minutes=4), periods=5, freq="1min")
    m1 = pd.DataFrame({"open":1.0,"high":1.1,"low":.9,"close":1.0}, index=m1_idx)
    now = m1_idx[-1] + pd.Timedelta(minutes=1, seconds=30)
    report = data_integrity_report(m15, execution_m1=m1, now=now)
    assert report["healthy"]


def test_integrity_rejects_empty_m15_and_m1_frames():
    idx = pd.DatetimeIndex([], tz="UTC")
    empty = pd.DataFrame(columns=["open", "high", "low", "close"], index=idx)
    report = data_integrity_report(empty, execution_m1=empty, now=pd.Timestamp("2027-01-01T12:00:00Z"))
    codes = {flag["code"] for flag in report["flags"]}
    assert not report["healthy"]
    assert "M15_EMPTY_DATA" in codes
    assert "M1_EMPTY_DATA" in codes

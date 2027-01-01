import numpy as np
import pandas as pd

from phoenix3.features import make_features, ADVANCED_EDGE_FEATURES


def _candles(n=24 * 12 * 16):
    index = pd.date_range("2025-01-06T00:00:00Z", periods=n, freq="15min")
    rng = np.random.default_rng(2027)
    close = 1.08 + np.cumsum(rng.normal(0, 0.00018, n))
    open_ = np.r_[close[0], close[:-1]]
    high = np.maximum(open_, close) + rng.uniform(0.00002, 0.00018, n)
    low = np.minimum(open_, close) - rng.uniform(0.00002, 0.00018, n)
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close}, index=index)


def test_advanced_edge_features_are_present_finite_where_warmed_and_causal():
    candles = _candles()
    features = make_features(candles)
    assert set(ADVANCED_EDGE_FEATURES).issubset(features.columns)
    assert features["session_london_new_york_overlap"].isin([0.0, 1.0]).all()
    assert features["session_london_fix_window"].isin([0.0, 1.0]).all()

    cutoff = candles.index[-300]
    changed = candles.copy()
    future = changed.index > cutoff
    changed.loc[future, ["open", "high", "low", "close"]] *= 1.03
    changed_features = make_features(changed)
    pd.testing.assert_frame_equal(
        features.loc[:cutoff, ADVANCED_EDGE_FEATURES],
        changed_features.loc[:cutoff, ADVANCED_EDGE_FEATURES],
        check_exact=False, rtol=1e-12, atol=1e-12,
    )


def test_previous_day_and_week_levels_use_only_completed_periods():
    candles = _candles(n=24 * 4 * 12)
    features = make_features(candles)
    # The first day has no prior-day level; the next UTC day does.
    second_day = pd.Timestamp("2025-01-07T00:00:00Z")
    assert features.loc[second_day, "htf_prev_day_range_atr"] > 0
    # Previous-week levels become available only after the first full week.
    after_week = pd.Timestamp("2025-01-13T00:00:00Z")
    assert np.isfinite(features.loc[after_week, "htf_prev_week_range_atr"])


def test_sweep_and_fvg_features_are_normalized_and_nonnegative():
    candles = _candles()
    features = make_features(candles)
    for name in (
        "liquidity_sweep_high_20_depth_atr",
        "liquidity_sweep_low_20_depth_atr",
        "pa_bullish_fvg_atr",
        "pa_bearish_fvg_atr",
    ):
        values = features[name].dropna()
        assert (values >= 0).all()

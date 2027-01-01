import numpy as np
import pandas as pd

from phoenix3.features import make_features


def _market_frames(rows=360):
    rng = np.random.default_rng(7301)
    start = pd.Timestamp("2025-01-06T00:00:00Z")
    m15_index = pd.date_range(start + pd.Timedelta(minutes=15),
                              periods=rows, freq="15min")
    returns = rng.normal(0, 0.00025, rows)
    close = 1.08 * np.cumprod(1 + returns)
    open_ = np.r_[1.08, close[:-1]]
    spread = rng.uniform(0.00002, 0.00012, rows)
    m15 = pd.DataFrame({
        "open": open_,
        "high": np.maximum(open_, close) + spread,
        "low": np.minimum(open_, close) - spread,
        "close": close,
        "volume": rng.integers(10, 100, rows),
    }, index=m15_index)

    m1_rows = rows * 15
    m1_index = pd.date_range(start, periods=m1_rows, freq="min")
    minute_returns = rng.normal(0, 0.00004, m1_rows)
    minute_close = 1.08 * np.cumprod(1 + minute_returns)
    minute_open = np.r_[1.08, minute_close[:-1]]
    minute_spread = rng.uniform(0.000005, 0.00003, m1_rows)
    m1 = pd.DataFrame({
        "open": minute_open,
        "high": np.maximum(minute_open, minute_close) + minute_spread,
        "low": np.minimum(minute_open, minute_close) - minute_spread,
        "close": minute_close,
        "volume": rng.integers(1, 10, m1_rows),
    }, index=m1_index)
    return m15, m1


def test_m15_features_are_invariant_to_all_future_m15_candle_changes():
    m15, m1 = _market_frames()
    split = 280
    baseline = make_features(m15, m1)

    changed = m15.copy()
    future = changed.index[split:]
    changed.loc[future, ["open", "high", "low", "close"]] *= 1.035
    changed.loc[future, "volume"] *= 7
    altered = make_features(changed, m1)

    # Features through the split candle may use that candle, but never later bars.
    pd.testing.assert_frame_equal(
        baseline.iloc[:split], altered.iloc[:split],
        check_exact=False, rtol=1e-11, atol=1e-12,
    )


def test_m1_microstructure_features_are_invariant_to_future_minute_changes():
    m15, m1 = _market_frames()
    split = 280
    cutoff = m15.index[split]
    baseline = make_features(m15, m1)

    changed = m1.copy()
    future = changed.index >= cutoff
    changed.loc[future, ["open", "high", "low", "close"]] *= 1.025
    changed.loc[future, "volume"] *= 9
    altered = make_features(m15, changed)

    pd.testing.assert_frame_equal(
        baseline.iloc[:split + 1], altered.iloc[:split + 1],
        check_exact=False, rtol=1e-11, atol=1e-12,
    )


def test_temporal_context_features_are_exact_prior_completed_rows():
    m15, m1 = _market_frames()
    features = make_features(m15, m1)
    for lag in (1, 2, 4, 8):
        for name in (
            "ret1", "ret4", "ret8", "realized_vol", "ema_gap_8_21",
            "rsi", "adx_14", "m1_ret_5", "m1_efficiency_15",
            "regime_trend_efficiency_20",
        ):
            column = f"{name}_lag{lag}"
            expected = features[name].shift(lag)
            pd.testing.assert_series_equal(
                features[column], expected, check_names=False,
                check_exact=False, rtol=1e-12, atol=1e-12,
            )


def test_temporal_window_mlp_is_registered_as_a_tournament_candidate():
    from phoenix3.engine import _models
    from sklearn.neural_network import MLPClassifier

    model = _models()["temporal_window_mlp"]
    assert isinstance(model[-1], MLPClassifier)
    assert model[-1].shuffle is False
    assert model[-1].early_stopping is False

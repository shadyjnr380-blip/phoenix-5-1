import numpy as np
import pandas as pd
import pytest

from phoenix3.analyst_benchmarks import analyst_strategy_tournament, _rule_scores


def _fixture(n=240):
    rng = np.random.default_rng(22)
    return pd.DataFrame({
        "ret8": rng.normal(size=n),
        "adx_14": rng.uniform(.1, .5, n),
        "ema_gap_8_21": rng.normal(size=n),
        "rsi": rng.uniform(.1, .9, n),
        "structure_break_up_20": rng.integers(0, 2, n),
        "structure_break_down_20": rng.integers(0, 2, n),
        "liquidity_sweep_high_rejection_20": rng.integers(0, 2, n),
        "liquidity_sweep_low_rejection_20": rng.integers(0, 2, n),
        "pa_lower_wick_fraction": rng.uniform(0, 1, n),
        "pa_upper_wick_fraction": rng.uniform(0, 1, n),
        "regime_trend_efficiency_20": rng.uniform(0, 1, n),
    })


def test_rule_analyst_benchmarks_are_finite_and_diverse():
    scores = _rule_scores(_fixture())
    assert set(scores) == {
        "human_trend_following", "human_mean_reversion",
        "human_breakout", "human_liquidity_reversal",
    }
    assert all(np.isfinite(x).all() for x in scores.values())


def test_analyst_benchmark_tunes_on_selection_and_reports_locked_test():
    data = _fixture()
    returns = np.random.default_rng(23).normal(0, .001, len(data))
    report = analyst_strategy_tournament(data, returns, np.arange(0, 120),
                                         np.arange(180, 240), .8)
    assert report["test_partition"] == "newest locked month; descriptive only"
    assert report["promotion_status"] == "NOT_PROMOTED_RESEARCH_ONLY"
    assert set(report["strategies"]) == {
        "human_trend_following", "human_mean_reversion",
        "human_breakout", "human_liquidity_reversal",
    }
    for result in report["strategies"].values():
        if result["status"] == "EVALUATED":
            assert result["locked_test_used_for_selection"] is False
            assert result["locked_test"]["signals"] >= 0


def test_analyst_benchmark_rejects_missing_features():
    with pytest.raises(ValueError, match="feature schema missing"):
        _rule_scores(pd.DataFrame({"ret8": [0.1]}))

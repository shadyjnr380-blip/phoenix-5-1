import numpy as np

from phoenix3.engine import _regime_ensemble_vote_directions


def test_regime_vote_uses_regime_specific_active_members():
    regimes = np.array(["trend", "range", "unknown"])
    probabilities = {
        "trend_expert": np.array([[.1, .1, .8], [.8, .1, .1], [.1, .1, .8]]),
        "range_expert": np.array([[.8, .1, .1], [.1, .1, .8], [.1, .1, .8]]),
    }
    weights = {
        "__GLOBAL__": {"trend_expert": .5, "range_expert": .5},
        "trend": {"trend_expert": 1.0, "range_expert": 0.0},
        "range": {"trend_expert": 0.0, "range_expert": 1.0},
    }
    ensemble = np.array([[.2, .1, .7], [.2, .1, .7], [.2, .1, .7]])
    result = _regime_ensemble_vote_directions(probabilities, regimes, weights, ensemble)
    assert result.tolist() == [1, 1, 1]


def test_regime_vote_rejects_missing_global_fallback():
    probabilities = {"a": np.array([[.2, .1, .7]])}
    with np.testing.assert_raises(KeyError):
        _regime_ensemble_vote_directions(
            probabilities, np.array(["unknown"]), {"trend": {"a": 1.0}},
            np.array([[.2, .1, .7]]),
        )


def test_regime_direction_uses_weighted_ensemble_when_member_majority_disagrees():
    regimes = np.array(["trend", "range"])
    probabilities = {
        "a": np.array([[.8, .1, .1], [.8, .1, .1]]),
        "b": np.array([[.8, .1, .1], [.8, .1, .1]]),
        "c": np.array([[.8, .1, .1], [.8, .1, .1]]),
    }
    weights = {
        "__GLOBAL__": {"a": .2, "b": .2, "c": .6},
        "trend": {"a": .2, "b": .2, "c": .6},
        "range": {"a": .2, "b": .2, "c": .6},
    }
    # The aggregate is authoritative: despite all three SELL member votes,
    # its weighted probabilities favour BUY in both regimes.
    ensemble = np.array([[.45, .05, .50], [.45, .05, .50]])
    result = _regime_ensemble_vote_directions(probabilities, regimes, weights, ensemble)
    assert result.tolist() == [1, 1]


def test_regime_direction_uses_weighted_ensemble_not_unweighted_member_majority_sell():
    regimes = np.array(["trend"])
    probabilities = {
        "a": np.array([[.8, .1, .1]]),
        "b": np.array([[.8, .1, .1]]),
        "c": np.array([[.8, .1, .1]]),
    }
    weights = {
        "__GLOBAL__": {"a": .2, "b": .2, "c": .6},
        "trend": {"a": .2, "b": .2, "c": .6},
    }
    ensemble = np.array([[.50, .05, .45]])
    result = _regime_ensemble_vote_directions(probabilities, regimes, weights, ensemble)
    assert result.tolist() == [-1]

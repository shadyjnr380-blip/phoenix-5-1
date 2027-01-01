import numpy as np
import pytest

from phoenix3.regime_ensemble import apply_regime_weights, fit_regime_weights


def test_small_regimes_shrink_to_global_weights():
    rng = np.random.default_rng(7)
    p1 = rng.dirichlet([2, 2, 2], size=240)
    p2 = rng.dirichlet([2, 2, 2], size=240)
    labels = rng.choice([-1, 0, 1], size=240)
    regimes = np.array(["quiet"] * 230 + ["rare"] * 10)
    base = {"tree": 0.7, "linear": 0.3}
    fitted = fit_regime_weights(
        {"tree": p1, "linear": p2}, labels, regimes, base,
        min_regime_rows=50, prior_strength=200,
    )
    assert fitted["rare"] == base
    assert sum(fitted["quiet"].values()) == pytest.approx(1.0)
    assert all(0 <= value <= 1 for value in fitted["quiet"].values())


def test_regime_weights_are_applied_and_probabilities_normalized():
    p_tree = np.tile([0.1, 0.1, 0.8], (4, 1))
    p_linear = np.tile([0.8, 0.1, 0.1], (4, 1))
    weights = {
        "__GLOBAL__": {"tree": 0.5, "linear": 0.5},
        "trend": {"tree": 0.99, "linear": 0.01},
        "range": {"tree": 0.01, "linear": 0.99},
    }
    result = apply_regime_weights(
        {"tree": p_tree, "linear": p_linear},
        np.array(["trend", "trend", "range", "unknown"]),
        weights,
    )
    assert result.shape == (4, 3)
    np.testing.assert_allclose(result.sum(axis=1), 1.0)
    assert result[0, 2] > result[2, 2]
    assert result[2, 0] > result[0, 0]
    np.testing.assert_allclose(result[3], [0.45, 0.1, 0.45])


def test_rejects_misaligned_or_invalid_probabilities():
    with pytest.raises(ValueError):
        fit_regime_weights(
            {"tree": np.ones((3, 3))}, np.array([-1, 0]), np.array(["a", "b"]),
            {"tree": 1.0},
        )
    with pytest.raises(ValueError):
        apply_regime_weights(
            {"tree": np.zeros((2, 3))}, np.array(["a", "b"]),
            {"__GLOBAL__": {"tree": 1.0}},
        )

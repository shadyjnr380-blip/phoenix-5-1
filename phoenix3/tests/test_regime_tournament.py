import numpy as np
import pytest

from phoenix3.regime_tournament import select_regime_experts


def test_regime_tournament_uses_final_fold_only_for_retain_decision():
    rng = np.random.default_rng(31)
    labels = [rng.choice([-1, 0, 1], size=100) for _ in range(3)]
    regimes = [np.array(["trend"] * 50 + ["range"] * 50) for _ in range(3)]
    probs = {}
    for name in ("a", "b"):
        probs[name] = []
        for y in labels:
            p = np.full((len(y), 3), 1 / 3)
            p[np.arange(len(y)), y + 1] = 0.6
            p /= p.sum(axis=1, keepdims=True)
            probs[name].append(p)
    result = select_regime_experts(
        probs, labels, regimes, {"a": 0.5, "b": 0.5},
        min_regime_rows=20, prior_strength=100,
    )
    assert result["validation_is_final_oof_fold_only"] is True
    assert result["training_oof_folds"] == 2
    assert result["mode"] in {"regime_adaptive", "global_fallback"}
    assert result["validation_rows"] == 100


def test_regime_tournament_rejects_misaligned_folds():
    with pytest.raises(ValueError):
        select_regime_experts(
            {"a": [np.ones((10, 3))] * 3},
            [np.zeros(10)] * 3,
            [np.array(["x"] * 10)] * 2,
            {"a": 1.0},
        )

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



def test_directional_oof_metrics_report_forced_accuracy_and_side_recall():
    from phoenix3.engine import _walk_forward_directional_metrics

    labels = [np.array([-1, -1, 1, 1, 0])]
    probabilities = [np.array([
        [0.8, 0.1, 0.1],  # correct SELL
        [0.1, 0.1, 0.8],  # incorrect BUY
        [0.1, 0.1, 0.8],  # correct BUY
        [0.8, 0.1, 0.1],  # incorrect SELL
        [0.2, 0.1, 0.7],  # WAIT label excluded from directional accuracy
    ])]
    result = _walk_forward_directional_metrics(probabilities, labels)
    assert result["forced_direction_accuracy_pct_excluding_wait"] == 50.0
    assert result["balanced_directional_recall_pct"] == 50.0
    assert result["buy_recall_pct"] == 50.0
    assert result["sell_recall_pct"] == 50.0
    assert result["decisive_rows"] == 4
    assert result["total_rows"] == 5
    assert result["predicted_buy_pct"] == 60.0
    assert result["diagnostic_only_not_used_for_model_selection"] is True


def test_directional_oof_metrics_reject_misaligned_probabilities():
    from phoenix3.engine import _walk_forward_directional_metrics

    with pytest.raises(ValueError):
        _walk_forward_directional_metrics(
            [np.ones((3, 3))], [np.array([-1, 1])]
        )

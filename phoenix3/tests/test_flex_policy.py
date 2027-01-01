import numpy as np
from phoenix3.engine import _flex_policy, _flex_decision


def test_flex_policy_is_selection_only_and_separate_from_qualified():
    probs = np.tile(np.array([[0.50, 0.20, 0.30]]), (100, 1))
    policy = _flex_policy(probs)
    assert policy["enabled"] is True
    assert policy["selection_only"] is True
    assert policy["experimental"] is True
    assert policy["thresholds"]["SELL"] >= 0.40
    assert policy["thresholds"]["BUY"] >= 0.40


def test_flex_decision_can_signal_at_lower_confidence_but_requires_margin():
    policy = {
        "enabled": True,
        "thresholds": {"SELL": 0.40, "BUY": 0.40},
        "min_directional_margin": 0.015,
    }
    assert _flex_decision(np.array([0.46, 0.28, 0.26]), policy) == "SELL"
    assert _flex_decision(np.array([0.25, 0.48, 0.27]), policy) == "WAIT"


def test_flex_policy_waits_when_selection_sample_is_too_small():
    policy = _flex_policy(np.tile(np.array([[0.5, 0.2, 0.3]]), (10, 1)))
    assert policy["enabled"] is False
    assert _flex_decision(np.array([0.7, 0.1, 0.2]), policy) == "WAIT"


def test_flex_policy_rejects_invalid_probabilities():
    probs = np.tile(np.array([[0.5, 0.2, 0.3]]), (40, 1))
    probs[0, 0] = np.nan
    try:
        _flex_policy(probs)
    except ValueError as exc:
        assert "finite" in str(exc)
    else:
        raise AssertionError("invalid probabilities must be rejected")

def test_flex_policy_rejects_zero_sum_probability_rows():
    probs = np.tile(np.array([[0.5, 0.2, 0.3]]), (40, 1))
    probs[0] = 0.0
    try:
        _flex_policy(probs)
    except ValueError as exc:
        assert "positive sums" in str(exc)
    else:
        raise AssertionError("zero-sum probabilities must be rejected")


def test_flex_policy_rejects_invalid_coverage_configuration():
    probs = np.tile(np.array([[0.5, 0.2, 0.3]]), (40, 1))
    try:
        _flex_policy(probs, target_side_coverage=1.2)
    except ValueError as exc:
        assert "target_side_coverage" in str(exc)
    else:
        raise AssertionError("invalid coverage must be rejected")


def test_flex_policy_reports_selection_frequency_without_claiming_profitability():
    probs = np.tile(np.array([[0.50, 0.20, 0.30]]), (100, 1))
    policy = _flex_policy(probs)
    assert policy["selection_rows"] == 100
    assert 0 <= policy["selection_signal_coverage_pct"] <= 100
    assert policy["experimental"] is True

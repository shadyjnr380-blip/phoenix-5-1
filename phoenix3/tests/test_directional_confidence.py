import numpy as np

from phoenix3.engine import (
    _apply_directional_confidence_calibrator,
    _directional_calibration_diagnostics,
    _directional_score,
    _fit_directional_confidence_calibrator,
    _validated_side_metrics,
    _decision_wait_reasons,
    _resolve_side_candidates,
)


def test_directional_score_is_for_the_actual_consensus_direction():
    probabilities = np.array([[0.30, 0.20, 0.50], [0.50, 0.20, 0.30]])
    directions = np.array([1, -1])
    scores = _directional_score(probabilities, directions)
    assert np.allclose(scores, [0.50 / 0.80, 0.50 / 0.80])


def test_directional_confidence_calibrator_maps_scores_to_empirical_hit_rates():
    scores = np.tile(np.linspace(0.50, 0.95, 20), 10)
    correct = (scores >= 0.73).astype(int)
    calibration = _fit_directional_confidence_calibrator(scores, correct)
    assert calibration["enabled"] is True
    mapped = _apply_directional_confidence_calibrator(np.array([0.55, 0.90]), calibration)
    assert mapped[0] < mapped[1]
    assert 0 <= mapped[0] <= 1
    assert 0 <= mapped[1] <= 1


def test_directional_confidence_fails_closed_without_enough_evidence():
    calibration = _fit_directional_confidence_calibrator(
        np.linspace(0.5, 0.9, 20), np.array([0, 1] * 10)
    )
    assert calibration["enabled"] is False
    raw = np.array([0.61])
    assert np.array_equal(_apply_directional_confidence_calibrator(raw, calibration), raw)


def test_locked_test_reliability_diagnostics_report_observed_accuracy_by_bin():
    confidence = np.array([0.71, 0.72, 0.75, 0.76, 0.77])
    directions = np.array([1, 1, 1, 1, 1])
    actual = np.array([1, 1, -1, 1, -1])
    result = _directional_calibration_diagnostics(confidence, directions, actual)
    assert result["rows"] == 5
    assert result["bins"][0]["count"] == 5
    assert result["bins"][0]["observed_directional_accuracy_pct"] == 60.0


def test_validation_rejects_sub_60_percent_even_when_payout_expectancy_is_positive():
    # A positive payout-adjusted expectancy alone is not enough to qualify a
    # side: the explicit minimum observed hit-rate floor remains 60%.
    returns = np.r_[np.ones(174), -np.ones(126)]
    labels = np.sign(returns).astype(int)
    probabilities = np.tile([0.1, 0.1, 0.8], (len(returns), 1))
    decisions = np.ones(len(returns), dtype=int)
    result = _validated_side_metrics(
        returns, labels, probabilities, decisions, side_code=1, payout=0.80
    )
    assert result["observed_win_rate_pct"] == 58.0
    assert result["validated"] is False
    assert result["validated_win_rate_pct"] is None


def test_wait_reason_diagnostics_separate_consensus_from_confidence_gates():
    reasons = _decision_wait_reasons(
        "BUY", 0.616,
        {"enabled": True},
        {"threshold": 0.70},
        {"validated": True},
        {"healthy": True},
    )
    assert reasons == ["CALIBRATED_CONFIDENCE_BELOW_THRESHOLD"]


def test_wait_reason_diagnostics_report_each_failed_gate():
    reasons = _decision_wait_reasons(
        "SELL", 0.616,
        {"enabled": False},
        None,
        {"validated": False},
        {"healthy": False},
    )
    assert reasons == [
        "DIRECTIONAL_CONFIDENCE_NOT_CALIBRATED",
        "NO_QUALIFIED_CONFIDENCE_THRESHOLD",
        "LOCKED_TEST_DIRECTION_NOT_VALIDATED",
        "MARKET_DATA_INTEGRITY_FAILED",
    ]



def test_independent_side_gates_choose_sell_when_buy_fails_and_sell_passes():
    assert _resolve_side_candidates(False, True) == ("SELL", None)


def test_independent_side_gates_choose_buy_when_sell_fails_and_buy_passes():
    assert _resolve_side_candidates(True, False) == ("BUY", None)


def test_independent_side_gates_wait_when_both_sides_pass():
    assert _resolve_side_candidates(True, True) == ("WAIT", "BOTH_SIDES_PASS_CONFLICT")


def test_independent_side_gates_wait_when_neither_side_passes():
    assert _resolve_side_candidates(False, False) == ("WAIT", "NO_SIDE_PASSED")

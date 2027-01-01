from __future__ import annotations
import json
import hashlib
from pathlib import Path
import numpy as np
import pandas as pd
from joblib import dump
from sklearn.ensemble import HistGradientBoostingClassifier, ExtraTreesClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from .features import FEATURES
from .validation import purged_partitions, wilson
from .benchmarks import payout_sensitivity, frequency_matched_random, momentum_baseline
from .analyst_benchmarks import analyst_strategy_tournament as analyst_strategy_tournament_fn

CLASSES = np.array([-1, 0, 1])  # SELL, WAIT/neutral, BUY
SUPPORTED_PAIRS = ("EURUSD", "GBPUSD")


def _artifact_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _verify_artifact(path, expected_sha256):
    if not expected_sha256 or _artifact_sha256(path) != expected_sha256:
        raise ValueError(f"Model artifact integrity check failed: {Path(path).name}")



def _validate_m15(candles: pd.DataFrame):
    if not isinstance(candles.index, pd.DatetimeIndex) or candles.index.tz is None:
        raise ValueError("M15 candles must have a timezone-aware DatetimeIndex")
    if candles.index.has_duplicates or not candles.index.is_monotonic_increasing:
        raise ValueError("M15 timestamps must be unique and increasing")
    deltas = candles.index.to_series().diff().dt.total_seconds().dropna()
    if deltas.empty or not np.isclose(float(deltas.median()), 900.0):
        raise ValueError("Input must contain 15-minute candles; median timestamp spacing must be 900 seconds")
    if ((candles.index.minute % 15 != 0) | (candles.index.second != 0) |
            (candles.index.microsecond != 0)).any():
        raise ValueError("M15 timestamps must align to exact 15-minute boundaries")
    required = {"open", "high", "low", "close"}
    if not required.issubset(candles.columns):
        raise ValueError("M15 candles need complete OHLC columns")
    prices = candles[["open", "high", "low", "close"]].apply(pd.to_numeric, errors="coerce")
    values = prices.to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError("M15 OHLC prices must be finite and positive")
    if (prices["high"] < prices[["open", "low", "close"]].max(axis=1)).any():
        raise ValueError("M15 high is below an OHLC component")
    if (prices["low"] > prices[["open", "high", "close"]].min(axis=1)).any():
        raise ValueError("M15 low is above an OHLC component")


def make_labels(candles: pd.DataFrame, expiry_bars: int, neutral_move: float):
    """Label from next candle OPEN to expiry candle CLOSE.

    For expiry_bars=1, a signal formed after candle i closes enters at candle
    i+1 open and settles at candle i+1 close. Missing-session/gap-crossing
    labels are discarded. Returns both model classes and raw price returns so
    binary trade wins/losses are evaluated by direction, not neutral class.
    """
    if expiry_bars < 1 or not np.isfinite(neutral_move) or neutral_move < 0:
        raise ValueError("Invalid expiry or neutral band")
    _validate_m15(candles)
    if not {"open", "close"}.issubset(candles.columns):
        raise ValueError("Candles need open and close")
    if not isinstance(candles.index, pd.DatetimeIndex) or candles.index.tz is None:
        raise ValueError("Candle index must be timezone-aware")
    entry = pd.to_numeric(candles["open"], errors="coerce").shift(-1)
    exit_price = pd.to_numeric(candles["close"], errors="coerce").shift(-expiry_bars)
    returns = exit_price / entry - 1.0
    labels = pd.Series(np.nan, index=candles.index, dtype=float)
    labels.loc[returns > neutral_move] = 1
    labels.loc[returns < -neutral_move] = -1
    labels.loc[returns.between(-neutral_move, neutral_move)] = 0

    # Require an uninterrupted sequence of observed bars between signal and
    # settlement. This excludes weekend/session gaps and missing candles.
    if len(candles) > 2:
        deltas = candles.index.to_series().diff().dt.total_seconds()
        step = float(deltas[deltas > 0].median())
        if np.isfinite(step) and step > 0:
            future_times = pd.Series(candles.index, index=candles.index).shift(-expiry_bars)
            elapsed = (future_times - candles.index.to_series()).dt.total_seconds()
            contiguous = elapsed.eq(step * expiry_bars)
            labels.loc[~contiguous] = np.nan
            returns.loc[~contiguous] = np.nan
    return labels, returns


def _validate_m1(execution_m1: pd.DataFrame):
    if not isinstance(execution_m1.index, pd.DatetimeIndex) or execution_m1.index.tz is None:
        raise ValueError("M1 execution candles must have a timezone-aware DatetimeIndex")
    if execution_m1.index.has_duplicates or not execution_m1.index.is_monotonic_increasing:
        raise ValueError("M1 execution timestamps must be unique and increasing")
    if ((execution_m1.index.second != 0) | (execution_m1.index.microsecond != 0)).any():
        raise ValueError("M1 execution timestamps must align to exact minute boundaries")
    deltas = execution_m1.index.to_series().diff().dt.total_seconds().dropna()
    if deltas.empty or not np.isclose(float(deltas.median()), 60.0):
        raise ValueError("Execution data must contain M1 candles with median spacing of 60 seconds")
    if not {"open", "high", "low", "close"}.issubset(execution_m1.columns):
        raise ValueError("M1 execution data needs OHLC columns")
    prices = execution_m1[["open", "high", "low", "close"]].apply(pd.to_numeric, errors="coerce")
    if not np.isfinite(prices.to_numpy()).all() or (prices <= 0).any().any():
        raise ValueError("M1 execution OHLC prices must be finite and positive")
    if (prices["high"] < prices[["open","low","close"]].max(axis=1)).any():
        raise ValueError("M1 execution high is below an OHLC component")
    if (prices["low"] > prices[["open","high","close"]].min(axis=1)).any():
        raise ValueError("M1 execution low is above an OHLC component")


def make_scheduled_labels(m15: pd.DataFrame, execution_m1: pd.DataFrame,
                          entry_lead_seconds=60, expiry_minutes=15, neutral_move=0.0):
    """Label the requested schedule: M15 close, +60s entry at M1 open, +15m expiry at M1 close."""
    if entry_lead_seconds != 60 or expiry_minutes != 15:
        raise ValueError("PHOENIX schedule is fixed to 60-second entry lead and 15-minute expiry")
    if not np.isfinite(neutral_move) or neutral_move < 0:
        raise ValueError("Invalid neutral band")
    _validate_m15(m15)
    execution_m1 = execution_m1.sort_index().copy()
    _validate_m1(execution_m1)
    signal_times = m15.index
    entry_times = signal_times + pd.Timedelta(seconds=entry_lead_seconds)
    expiry_bar_starts = entry_times + pd.Timedelta(minutes=expiry_minutes - 1)
    entry = pd.to_numeric(execution_m1["open"], errors="coerce").reindex(entry_times)
    exit_price = pd.to_numeric(execution_m1["close"], errors="coerce").reindex(expiry_bar_starts)
    valid = entry.notna().to_numpy() & exit_price.notna().to_numpy()
    # Require every one-minute bar from scheduled entry through expiry settlement.
    for offset in range(expiry_minutes):
        valid &= (entry_times + pd.Timedelta(minutes=offset)).isin(execution_m1.index)
    returns = pd.Series(exit_price.to_numpy() / entry.to_numpy() - 1.0,
                        index=signal_times, dtype=float)
    labels = pd.Series(np.nan, index=signal_times, dtype=float)
    labels.loc[returns > neutral_move] = 1
    labels.loc[returns < -neutral_move] = -1
    labels.loc[returns.between(-neutral_move, neutral_move)] = 0
    labels.iloc[~valid] = np.nan
    returns.iloc[~valid] = np.nan
    return labels, returns


def _models(seed=41):
    """Diverse, deliberately regularized candidates for chronological tournament testing."""
    return {
        "logistic": make_pipeline(
            SimpleImputer(strategy="median"), StandardScaler(),
            LogisticRegression(C=.12, max_iter=2000, class_weight="balanced", random_state=seed)
        ),
        "logistic_strong_regularization": make_pipeline(
            SimpleImputer(strategy="median"), StandardScaler(),
            LogisticRegression(C=.025, max_iter=2000, class_weight="balanced", random_state=seed + 1)
        ),
        "extra_trees": make_pipeline(
            SimpleImputer(strategy="median"),
            ExtraTreesClassifier(n_estimators=350, min_samples_leaf=12, max_features=.75,
                                 class_weight="balanced", n_jobs=-1, random_state=seed)
        ),
        "extra_trees_conservative": make_pipeline(
            SimpleImputer(strategy="median"),
            ExtraTreesClassifier(n_estimators=500, min_samples_leaf=22, max_features=.55,
                                 max_depth=10, class_weight="balanced", n_jobs=-1,
                                 random_state=seed + 2)
        ),
        "random_forest": make_pipeline(
            SimpleImputer(strategy="median"),
            RandomForestClassifier(n_estimators=350, max_depth=9, min_samples_leaf=14,
                                   max_features=.75, class_weight="balanced_subsample",
                                   n_jobs=-1, random_state=seed)
        ),
        "random_forest_conservative": make_pipeline(
            SimpleImputer(strategy="median"),
            RandomForestClassifier(n_estimators=500, max_depth=6, min_samples_leaf=22,
                                   max_features=.55, class_weight="balanced_subsample",
                                   n_jobs=-1, random_state=seed + 3)
        ),
        "hist_gradient": make_pipeline(
            SimpleImputer(strategy="median"),
            HistGradientBoostingClassifier(max_iter=220, learning_rate=.045, max_leaf_nodes=15,
                                            l2_regularization=2.0, min_samples_leaf=30,
                                            random_state=seed)
        ),
        "hist_gradient_conservative": make_pipeline(
            SimpleImputer(strategy="median"),
            HistGradientBoostingClassifier(max_iter=320, learning_rate=.025, max_leaf_nodes=7,
                                            l2_regularization=4.0, min_samples_leaf=40,
                                            class_weight="balanced", random_state=seed + 4)
        ),
        "temporal_window_mlp": make_pipeline(
            SimpleImputer(strategy="median"), StandardScaler(),
            MLPClassifier(hidden_layer_sizes=(48, 24), activation="tanh", solver="adam",
                          alpha=0.03, learning_rate_init=0.0005, max_iter=140,
                          early_stopping=False, shuffle=False, random_state=seed + 5)
        )
    }


def _select_model_tournament_winner(scorecard):
    """Choose solely by candidate-selection log loss; never inspect lockbox fields."""
    if not isinstance(scorecard, dict) or not scorecard:
        raise ValueError("Model tournament needs a non-empty scorecard")
    ranked = []
    for name, metrics in scorecard.items():
        if not isinstance(metrics, dict):
            raise ValueError("Each model tournament entry must be a metric mapping")
        try:
            loss = float(metrics["selection_log_loss"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Each candidate needs a finite selection_log_loss") from exc
        if not np.isfinite(loss) or loss < 0:
            raise ValueError("Candidate selection log loss must be finite and non-negative")
        ranked.append((loss, str(name)))
    return min(ranked)[1]


def _causal_hard_negative_sample_weights(X, y, seed=7401):
    """Estimate hard cases using expanding, past-only predictions inside the training partition.

    Each row is scored only by a probe fitted to earlier rows, with a two-row
    purge for the label horizon. The locked test and future rows never enter
    this weighting calculation. Weights are deliberately capped to avoid
    letting noisy labels dominate the fit.
    """
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=int)
    if X.ndim != 2 or len(X) != len(y) or not np.isin(y, CLASSES).all():
        raise ValueError("Hard-negative weighting requires aligned training features and labels")
    weights = np.ones(len(y), dtype=float)
    scored = hard_errors = neutral_false_positives = 0
    if len(y) < 180:
        return weights, {
            "enabled": False, "reason": "insufficient_training_rows_for_causal_oof",
            "rows": int(len(y)), "scored_rows": 0, "hard_errors_upweighted": 0,
            "neutral_false_positives_upweighted": 0, "max_weight": 1.0,
        }
    from sklearn.impute import SimpleImputer
    from sklearn.pipeline import make_pipeline
    from sklearn.ensemble import HistGradientBoostingClassifier
    start = max(100, int(len(y) * 0.50))
    boundaries = np.linspace(start, len(y), 5, dtype=int)
    for block_no in range(4):
        left, right = int(boundaries[block_no]), int(boundaries[block_no + 1])
        if right <= left:
            continue
        fit_end = max(0, left - 2)
        fit_rows = np.arange(fit_end, dtype=int)
        if len(fit_rows) < 80:
            continue
        probe = make_pipeline(
            SimpleImputer(strategy="median"),
            HistGradientBoostingClassifier(
                max_iter=100, learning_rate=0.04, max_leaf_nodes=7,
                l2_regularization=3.0, min_samples_leaf=max(12, min(30, len(fit_rows)//20)),
                random_state=seed + block_no,
            ),
        )
        probe.fit(X[fit_rows], y[fit_rows])
        raw = _align_proba(probe, X[left:right])
        directional_mass = np.maximum(raw[:, 0] + raw[:, 2], 1e-9)
        side_confidence = np.maximum(raw[:, 0], raw[:, 2]) / directional_mass
        predicted = np.where(raw[:, 2] >= raw[:, 0], 1, -1)
        actual = y[left:right]
        wrong_direction = (actual != 0) & (predicted != actual) & (side_confidence >= 0.55)
        neutral_false_positive = (actual == 0) & (side_confidence >= 0.60)
        weights[left:right][wrong_direction] = 1.5
        weights[left:right][neutral_false_positive] = 1.25
        scored += right - left
        hard_errors += int(wrong_direction.sum())
        neutral_false_positives += int(neutral_false_positive.sum())
    return weights, {
        "enabled": bool(hard_errors or neutral_false_positives),
        "method": "expanding_past_only_oof_hard_negative_weighting",
        "purged_rows_before_each_scored_block": 2,
        "rows": int(len(y)), "scored_rows": int(scored),
        "hard_errors_upweighted": int(hard_errors),
        "neutral_false_positives_upweighted": int(neutral_false_positives),
        "hard_error_weight": 1.5, "neutral_false_positive_weight": 1.25,
        "max_weight": float(weights.max()),
        "locked_test_used": False,
    }


def _fit_with_sample_weights(model, X, y, sample_weight=None):
    """Fit sklearn pipelines with sample weights where the final estimator supports them."""
    if sample_weight is None:
        model.fit(X, y)
        return False
    final_step = model.steps[-1][0] if hasattr(model, "steps") else None
    if final_step is None:
        try:
            model.fit(X, y, sample_weight=sample_weight)
            return True
        except TypeError:
            model.fit(X, y)
            return False
    try:
        model.fit(X, y, **{final_step + "__sample_weight": sample_weight})
        return True
    except TypeError:
        model.fit(X, y)
        return False


def _walk_forward_candidate_score(X, y, folds, model_factory, instability_penalty=0.25,
                                  return_oof=False):
    """Refit and recalibrate a candidate using only data before each validation fold."""
    from sklearn.isotonic import IsotonicRegression
    X = np.asarray(X, dtype=float)
    raw_y = np.asarray(y)
    if X.ndim != 2 or X.shape[0] != len(raw_y) or not folds:
        raise ValueError("Walk-forward candidate inputs must be aligned and non-empty")
    if not np.isfinite(X).all() and np.isinf(X).any():
        raise ValueError("Walk-forward features must not contain infinite values")
    try:
        numeric_y = raw_y.astype(float)
    except (TypeError, ValueError) as exc:
        raise ValueError("Walk-forward labels must be numeric SELL=-1, WAIT=0, BUY=1") from exc
    if (not np.isfinite(numeric_y).all()
            or not np.equal(numeric_y, np.rint(numeric_y)).all()
            or not np.isin(numeric_y, CLASSES).all()):
        raise ValueError("Walk-forward labels must be exact classes SELL=-1, WAIT=0, BUY=1")
    y = numeric_y.astype(int)
    fold_probabilities, fold_labels = [], []
    previous_end = -1
    for fold in folds:
        raw_fold = np.asarray(fold)
        try:
            numeric_fold = raw_fold.astype(float)
        except (TypeError, ValueError) as exc:
            raise ValueError("Walk-forward folds must contain integer row indices") from exc
        if (raw_fold.ndim != 1 or len(raw_fold) < 1
                or not np.isfinite(numeric_fold).all()
                or not np.equal(numeric_fold, np.rint(numeric_fold)).all()):
            raise ValueError("Walk-forward folds must contain integer row indices")
        fold = numeric_fold.astype(int)
        if (np.any(np.diff(fold) <= 0) or fold[0] <= previous_end
                or fold[0] < 0 or fold[-1] >= len(y)):
            raise ValueError("Walk-forward folds must be ordered, disjoint, and within the data")
        previous_end = int(fold[-1])
        start = int(fold[0])
        history_end = start - 2  # purge the two-bar label horizon before validation
        history = np.arange(max(0, history_end), dtype=int)
        if len(history) < 100:
            raise ValueError("Insufficient pre-fold history for walk-forward refitting")
        split = int(len(history) * 0.80)
        fit_rows = history[:max(0, split - 2)]
        calibration_rows = history[split:]
        if len(fit_rows) < 50 or len(calibration_rows) < 20:
            raise ValueError("Insufficient fit/calibration rows in walk-forward fold")
        model = model_factory()
        model.fit(X[fit_rows], y[fit_rows])
        raw_cal = _align_proba(model, X[calibration_rows])
        maps = {}
        for k in range(3):
            truth = (y[calibration_rows] == CLASSES[k]).astype(int)
            if truth.min() == truth.max():
                maps[k] = None
            else:
                iso = IsotonicRegression(out_of_bounds="clip").fit(raw_cal[:, k], truth)
                maps[k] = (iso.X_thresholds_, iso.y_thresholds_)
        raw_eval = _align_proba(model, X[fold])
        calibrated = np.zeros_like(raw_eval)
        for k in range(3):
            if maps[k] is None:
                calibrated[:, k] = raw_eval[:, k]
            else:
                calibrated[:, k] = np.interp(raw_eval[:, k], maps[k][0], maps[k][1])
        calibrated = np.clip(calibrated, 1e-5, None)
        calibrated /= calibrated.sum(axis=1, keepdims=True)
        fold_probabilities.append(calibrated)
        fold_labels.append(y[fold])
    result = _walk_forward_log_loss(fold_probabilities, fold_labels,
                                    instability_penalty=instability_penalty)
    all_probs = np.concatenate(fold_probabilities, axis=0)
    all_labels = np.concatenate(fold_labels, axis=0) + 1
    result["mean_brier_score"] = float(np.mean(
        (all_probs - np.eye(3)[all_labels]) ** 2
    ))
    result["fold_rows"] = [int(len(labels)) for labels in fold_labels]
    if return_oof:
        result["fold_probabilities"] = fold_probabilities
        result["fold_labels"] = fold_labels
    return result


def _walk_forward_directional_metrics(fold_probabilities, fold_labels):
    """Report forced BUY/SELL OOF quality without using the locked test."""
    if len(fold_probabilities) == 0 or len(fold_probabilities) != len(fold_labels):
        raise ValueError("Directional OOF metrics need matching non-empty folds")
    fold_accuracy = []
    fold_balanced = []
    total_correct = total_decisive = 0
    total_buy_correct = total_buy = 0
    total_sell_correct = total_sell = 0
    total_predicted_buy = total_rows = 0
    for probabilities, labels in zip(fold_probabilities, fold_labels):
        p = np.asarray(probabilities, dtype=float)
        y = np.asarray(labels, dtype=int)
        if p.shape != (len(y), 3) or len(y) == 0:
            raise ValueError("Directional OOF folds need aligned N x 3 probabilities and labels")
        if (not np.isfinite(p).all() or (p < 0).any()
                or not np.isin(y, CLASSES).all()):
            raise ValueError("Directional OOF fold contains invalid probabilities or labels")
        if (p.sum(axis=1) <= 0).any():
            raise ValueError("Directional OOF probability rows must have positive mass")
        p = p / p.sum(axis=1, keepdims=True)
        predicted = np.where(p[:, 2] >= p[:, 0], 1, -1)
        decisive = y != 0
        correct = predicted == y
        decisive_count = int(decisive.sum())
        correct_count = int((correct & decisive).sum())
        buy_mask = y == 1
        sell_mask = y == -1
        buy_count = int(buy_mask.sum())
        sell_count = int(sell_mask.sum())
        buy_correct = int((correct & buy_mask).sum())
        sell_correct = int((correct & sell_mask).sum())
        total_correct += correct_count
        total_decisive += decisive_count
        total_buy_correct += buy_correct
        total_buy += buy_count
        total_sell_correct += sell_correct
        total_sell += sell_count
        total_predicted_buy += int((predicted == 1).sum())
        total_rows += len(y)
        fold_accuracy.append(100.0 * correct_count / decisive_count if decisive_count else None)
        recalls = []
        if buy_count:
            recalls.append(buy_correct / buy_count)
        if sell_count:
            recalls.append(sell_correct / sell_count)
        fold_balanced.append(100.0 * float(np.mean(recalls)) if recalls else None)

    accuracy = 100.0 * total_correct / total_decisive if total_decisive else None
    recalls = []
    if total_buy:
        recalls.append(total_buy_correct / total_buy)
    if total_sell:
        recalls.append(total_sell_correct / total_sell)
    balanced = 100.0 * float(np.mean(recalls)) if recalls else None
    valid_folds = [v for v in fold_accuracy if v is not None]
    return {
        "forced_direction_accuracy_pct_excluding_wait": accuracy,
        "balanced_directional_recall_pct": balanced,
        "buy_recall_pct": 100.0 * total_buy_correct / total_buy if total_buy else None,
        "sell_recall_pct": 100.0 * total_sell_correct / total_sell if total_sell else None,
        "predicted_buy_pct": 100.0 * total_predicted_buy / total_rows if total_rows else None,
        "decisive_rows": int(total_decisive),
        "total_rows": int(total_rows),
        "fold_accuracy_pct_excluding_wait": fold_accuracy,
        "fold_balanced_directional_recall_pct": fold_balanced,
        "fold_accuracy_std_pct": float(np.std(valid_folds)) if len(valid_folds) > 1 else 0.0,
        "diagnostic_only_not_used_for_model_selection": True,
    }



def _walk_forward_selective_directional_metrics(
    fold_probabilities, fold_labels, thresholds=(0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 0.90)
):
    """Measure OOF directional accuracy/coverage at fixed confidence cutoffs.

    Confidence is the larger BUY/SELL probability divided by total directional
    probability. It is a ranking score, not a calibrated win probability.
    Neutral outcomes are excluded from directional accuracy but retained in
    coverage accounting. No threshold is selected from these diagnostics.
    """
    if not fold_probabilities or len(fold_probabilities) != len(fold_labels):
        raise ValueError("Selective OOF metrics need matching non-empty folds")
    cutoffs = tuple(float(value) for value in thresholds)
    if (not cutoffs or any(not np.isfinite(v) or v < 0.5 or v > 1 for v in cutoffs)
            or tuple(sorted(set(cutoffs))) != cutoffs):
        raise ValueError("Confidence thresholds must be unique, increasing and within [0.5, 1]")
    prepared = []
    total_rows = 0
    for probabilities, labels in zip(fold_probabilities, fold_labels):
        p = np.asarray(probabilities, dtype=float)
        y = np.asarray(labels, dtype=int)
        if p.shape != (len(y), 3) or len(y) == 0:
            raise ValueError("Selective OOF folds need aligned N x 3 probabilities and labels")
        if (not np.isfinite(p).all() or (p < 0).any()
                or not np.isin(y, CLASSES).all()):
            raise ValueError("Selective OOF fold contains invalid probabilities or labels")
        sums = p.sum(axis=1)
        if (sums <= 0).any():
            raise ValueError("Selective OOF probability rows must have positive mass")
        p = p / sums[:, None]
        directional_mass = p[:, 0] + p[:, 2]
        confidence = np.divide(
            np.maximum(p[:, 0], p[:, 2]), directional_mass,
            out=np.full(len(y), 0.5, dtype=float), where=directional_mass > 1e-12
        )
        predicted = np.where(p[:, 2] >= p[:, 0], 1, -1)
        prepared.append((confidence, predicted, y))
        total_rows += len(y)

    results = []
    for threshold in cutoffs:
        selected = correct = decisive = wins_buy = total_buy = wins_sell = total_sell = 0
        fold_details = []
        for confidence, predicted, truth in prepared:
            mask = confidence >= threshold
            selected += int(mask.sum())
            directional = mask & (truth != 0)
            n = int(directional.sum())
            w = int((predicted[directional] == truth[directional]).sum())
            correct += w
            decisive += n
            buy = directional & (truth == 1)
            sell = directional & (truth == -1)
            wins_buy += int((predicted[buy] == 1).sum())
            total_buy += int(buy.sum())
            wins_sell += int((predicted[sell] == -1).sum())
            total_sell += int(sell.sum())
            interval = wilson(w, n) if n else None
            fold_details.append({
                "selected_rows": int(mask.sum()), "decisive_rows": n,
                "wins": w, "losses": int(n - w),
                "accuracy_pct_excluding_wait": 100.0*w/n if n else None,
                "wilson_95_pct": [100.0*value for value in interval] if interval else None,
            })
        aggregate_interval = wilson(correct, decisive) if decisive else None
        valid_fold_accuracies = [
            fold["accuracy_pct_excluding_wait"] for fold in fold_details
            if fold["accuracy_pct_excluding_wait"] is not None
        ]
        valid_fold_lowers = [
            fold["wilson_95_pct"][0] for fold in fold_details
            if fold["wilson_95_pct"] is not None
        ]
        results.append({
            "confidence_threshold": threshold,
            "selected_rows": int(selected),
            "coverage_pct_all_rows": 100.0*selected/total_rows if total_rows else 0.0,
            "decisive_rows": int(decisive),
            "wins": int(correct),
            "losses": int(decisive-correct),
            "accuracy_pct_excluding_wait": 100.0*correct/decisive if decisive else None,
            "wilson_95_pct": [100.0*value for value in aggregate_interval] if aggregate_interval else None,
            "minimum_fold_decisive_rows": min(
                (fold["decisive_rows"] for fold in fold_details), default=0
            ),
            "worst_fold_accuracy_pct": min(valid_fold_accuracies) if valid_fold_accuracies else None,
            "worst_fold_wilson_lower_95_pct": min(valid_fold_lowers) if valid_fold_lowers else None,
            "fold_accuracy_std_pct": float(np.std(valid_fold_accuracies)) if len(valid_fold_accuracies) > 1 else None,
            "buy_recall_pct": 100.0*wins_buy/total_buy if total_buy else None,
            "sell_recall_pct": 100.0*wins_sell/total_sell if total_sell else None,
            "folds": fold_details,
            "diagnostic_only_not_used_for_threshold_selection": True,
        })
    return {
        "definition": "max(P_BUY,P_SELL)/(P_BUY+P_SELL); ranking score, not calibrated win probability",
        "accuracy_denominator": "selected non-neutral outcomes; ties/WAIT excluded",
        "coverage_denominator": "all OOF rows, including neutral outcomes",
        "thresholds": results,
    }


def _select_ensemble_weights(candidate_folds, fold_labels, instability_penalty=0.25,
                             regularization=0.02):
    """Learn blend weights on earlier OOF folds and verify on the final untouched fold.

    The final fold is never used to fit weights or choose the training-fold
    champion. It is a chronological internal validation fold, not the locked
    test partition. A blend is retained only if it beats that champion on this
    held-out fold; otherwise the champion is used.
    """
    from scipy.optimize import minimize
    if not isinstance(candidate_folds, dict) or len(candidate_folds) < 2:
        raise ValueError("Ensemble selection needs at least two named candidates")
    names = list(candidate_folds)
    fold_count = len(fold_labels)
    if fold_count < 3 or any(len(candidate_folds[name]) != fold_count for name in names):
        raise ValueError("Ensemble selection needs at least three matching chronological folds")
    labels = [np.asarray(v, dtype=int) for v in fold_labels]
    normalized = {}
    training_metrics = {}
    for name in names:
        folds = []
        for probabilities, truth in zip(candidate_folds[name], labels):
            p = np.asarray(probabilities, dtype=float)
            if p.shape != (len(truth), 3) or not np.isfinite(p).all() or (p < 0).any():
                raise ValueError("Candidate OOF probabilities must be finite aligned N x 3 arrays")
            sums = p.sum(axis=1)
            if (sums <= 0).any():
                raise ValueError("Candidate OOF probability rows must have positive sums")
            folds.append(p / sums[:, None])
        normalized[name] = folds
        training_metrics[name] = _walk_forward_log_loss(
            folds[:-1], labels[:-1], instability_penalty
        )

    best_name = min(names, key=lambda name: training_metrics[name]["robust_log_loss"])
    uniform = np.full(len(names), 1.0 / len(names), dtype=float)
    penalty = float(instability_penalty)
    ridge = float(regularization)
    if not np.isfinite(penalty) or penalty < 0 or not np.isfinite(ridge) or ridge < 0:
        raise ValueError("Ensemble penalties must be finite and non-negative")

    def fold_losses(weights, indices):
        losses = []
        for fold_index in indices:
            truth = labels[fold_index]
            p = sum(weights[i] * normalized[name][fold_index]
                    for i, name in enumerate(names))
            p = np.clip(p, 1e-12, 1.0)
            p /= p.sum(axis=1, keepdims=True)
            losses.append(float(-np.mean(np.log(p[np.arange(len(truth)), truth + 1]))))
        return np.asarray(losses, dtype=float)

    training_indices = list(range(fold_count - 1))
    def objective(weights):
        losses = fold_losses(weights, training_indices)
        return float(losses.mean() + penalty * losses.std()
                     + ridge * np.sum((weights - uniform) ** 2))

    constraints = ({"type": "eq", "fun": lambda w: float(np.sum(w) - 1.0)},)
    starts = [uniform, np.eye(len(names))[names.index(best_name)]]
    results = [minimize(objective, start, method="SLSQP",
                        bounds=[(0.0, 1.0)] * len(names), constraints=constraints,
                        options={"maxiter": 300, "ftol": 1e-10}) for start in starts]
    valid = [r for r in results if r.success and np.isfinite(r.x).all()
             and np.all(r.x >= -1e-7) and np.all(r.x <= 1.0 + 1e-7)]
    if not valid:
        weights = np.eye(len(names))[names.index(best_name)]
    else:
        weights = min(valid, key=lambda r: objective(r.x)).x
        weights = np.clip(weights, 0.0, 1.0)
        weights /= weights.sum()

    # This final chronological fold is used only for the retain/reject decision.
    holdout_index = fold_count - 1
    ensemble_holdout_loss = float(fold_losses(weights, [holdout_index])[0])
    champion_holdout_loss = float(fold_losses(
        np.eye(len(names))[names.index(best_name)], [holdout_index]
    )[0])
    retained = bool(ensemble_holdout_loss + 1e-8 < champion_holdout_loss)
    if not retained:
        weights = np.eye(len(names))[names.index(best_name)]
        ensemble_holdout_loss = champion_holdout_loss
    return {
        "weights": {name: float(weight) for name, weight in zip(names, weights)},
        "mode": "weighted_ensemble" if retained else "best_single_model",
        "best_single_model": best_name,
        "best_single_robust_log_loss": champion_holdout_loss,
        "ensemble_robust_log_loss": ensemble_holdout_loss,
        "fold_log_losses": [float(v) for v in fold_losses(weights, [holdout_index])],
        "weight_fit_folds": int(fold_count - 1),
        "held_out_validation_fold": int(holdout_index),
        "held_out_validation_only": True,
        "regularization": ridge,
        "instability_penalty": penalty,
        "retained_only_if_better_than_best_single": True
    }


def _walk_forward_log_loss(fold_probabilities, fold_labels, instability_penalty=0.25):
    """Aggregate disjoint chronological fold losses and penalize unstable candidates."""
    if len(fold_probabilities) < 2 or len(fold_probabilities) != len(fold_labels):
        raise ValueError("Walk-forward scoring needs matching probability and label folds")
    losses = []
    for probabilities, labels in zip(fold_probabilities, fold_labels):
        p = np.asarray(probabilities, dtype=float)
        y = np.asarray(labels, dtype=int)
        if p.ndim != 2 or p.shape != (len(y), 3) or len(y) == 0:
            raise ValueError("Each walk-forward fold needs aligned N x 3 probabilities and labels")
        if not np.isfinite(p).all() or (p < 0).any() or not np.isin(y, CLASSES).all():
            raise ValueError("Walk-forward fold contains invalid probabilities or labels")
        sums = p.sum(axis=1)
        if (sums <= 0).any():
            raise ValueError("Walk-forward probability rows must have positive sums")
        p = np.clip(p / sums[:, None], 1e-12, 1.0)
        losses.append(float(-np.mean(np.log(p[np.arange(len(y)), y + 1]))))
    mean_loss = float(np.mean(losses))
    std_loss = float(np.std(losses))
    penalty = float(instability_penalty)
    if not np.isfinite(penalty) or penalty < 0:
        raise ValueError("Walk-forward instability penalty must be finite and non-negative")
    return {"mean_log_loss": mean_loss, "std_log_loss": std_loss,
            "robust_log_loss": mean_loss + penalty * std_loss,
            "fold_log_losses": losses}


def _align_proba(model, X):
    raw = model.predict_proba(X)
    out = np.full((len(X), 3), 1e-6)
    for j, c in enumerate(model.classes_):
        out[:, int(c) + 1] = raw[:, j]
    out /= out.sum(axis=1, keepdims=True)
    return out


def _metrics(actual_returns, y, p, chosen, payout):
    # Validate raw classes before integer conversion: casting first would silently
    # turn malformed values such as 0.7 into WAIT and contaminate research metrics.
    actual_returns = np.asarray(actual_returns, dtype=float)
    raw_y = np.asarray(y)
    raw_chosen = np.asarray(chosen)
    p = np.asarray(p, dtype=float)
    try:
        payout = float(payout)
    except (TypeError, ValueError) as exc:
        raise ValueError("payout must be a finite net return fraction in (0, 1]") from exc
    if not np.isfinite(payout) or not 0 < payout <= 1:
        raise ValueError("payout must be a finite net return fraction in (0, 1]")
    if raw_y.ndim != 1 or raw_chosen.ndim != 1:
        raise ValueError("returns, labels, and decisions must be one-dimensional")
    try:
        numeric_y = raw_y.astype(float)
        numeric_chosen = raw_chosen.astype(float)
    except (TypeError, ValueError) as exc:
        raise ValueError("labels and decisions must be numeric SELL=-1, WAIT=0, BUY=1") from exc
    if (not np.isfinite(numeric_y).all() or not np.isfinite(numeric_chosen).all()
            or not np.equal(numeric_y, np.rint(numeric_y)).all()
            or not np.equal(numeric_chosen, np.rint(numeric_chosen)).all()):
        raise ValueError("labels and decisions must be exact integer classes")
    y = numeric_y.astype(int)
    chosen = numeric_chosen.astype(int)
    if actual_returns.ndim != 1 or y.ndim != 1 or chosen.ndim != 1:
        raise ValueError("returns, labels, and decisions must be one-dimensional")
    if not (len(actual_returns) == len(y) == len(chosen)) or len(y) == 0:
        raise ValueError("returns, labels, and decisions must have equal non-zero lengths")
    if not np.isfinite(actual_returns).all():
        raise ValueError("actual returns must be finite")
    if not np.isin(y, CLASSES).all() or not np.isin(chosen, CLASSES).all():
        raise ValueError("labels and decisions must use only SELL=-1, WAIT=0, BUY=1")
    if p.shape != (len(y), 3) or not np.isfinite(p).all() or (p < 0).any():
        raise ValueError("probabilities must be a finite non-negative N x 3 matrix")
    row_sums = p.sum(axis=1)
    if not np.isfinite(row_sums).all() or (row_sums <= 0).any():
        raise ValueError("each probability row must have a finite positive sum")
    p = p / row_sums[:, None]
    if not np.isfinite(p).all():
        raise ValueError("normalized probabilities must remain finite")
    mask = chosen != 0
    n = int(mask.sum())
    trade_returns = np.asarray(actual_returns)[mask]
    sides = np.asarray(chosen)[mask]
    signed = trade_returns * sides
    wins = int((signed > 0).sum())
    losses = int((signed < 0).sum())
    ties = int((signed == 0).sum())
    decided = wins + losses
    profits = np.where(signed > 0, payout, np.where(signed < 0, -1.0, 0.0))
    longest = streak = 0
    for result in signed:
        if result < 0:
            streak += 1
            longest = max(longest, streak)
        else:
            streak = 0
    truth = np.asarray(y, dtype=int) + 1
    probabilities = np.clip(np.asarray(p, dtype=float), 1e-12, 1.0)
    confidence = probabilities.max(axis=1)
    correct = probabilities.argmax(axis=1) == truth
    calibration_error = 0.0
    calibration_bins = []
    for lower in np.linspace(0.0, 0.9, 10):
        upper = lower + 0.1
        bin_mask = (confidence >= lower) & ((confidence < upper) | ((upper >= 1.0) & (confidence <= upper)))
        if bin_mask.any():
            mean_confidence = float(confidence[bin_mask].mean())
            mean_accuracy = float(correct[bin_mask].mean())
            calibration_error += float(bin_mask.mean() * abs(mean_accuracy - mean_confidence))
            calibration_bins.append({
                "lower": float(lower), "upper": float(upper),
                "count": int(bin_mask.sum()), "mean_confidence": mean_confidence,
                "accuracy": mean_accuracy,
            })
    return {
        "rows": int(len(y)),
        "signals": n,
        "coverage_pct": 100 * n / len(y) if len(y) else 0.0,
        "wins": wins,
        "losses": losses,
        "ties": ties,
        # Accuracy and expectancy are undefined when the policy emits no trades.
        # Returning 0% would falsely imply observed losses rather than zero coverage.
        "accuracy_pct_excluding_ties": 100 * wins / decided if decided else None,
        "accuracy_wilson_95_pct_excluding_ties": [100 * x for x in wilson(wins, decided)] if decided else [None, None],
        "net_profit_stakes": float(profits.sum()),
        "expectancy_per_stake": float(profits.mean()) if n else None,
        "break_even_win_rate_pct": float(100.0 / (1.0 + payout)),
        "longest_losing_streak": int(longest),
        "brier_score": float(np.mean((probabilities - np.eye(3)[truth]) ** 2)),
        "log_loss": float(-np.mean(np.log(probabilities[np.arange(len(truth)), truth]))),
        "expected_calibration_error_10bin": calibration_error,
        "calibration_bins": calibration_bins,
    }




def _directional_score(probabilities, directions):
    """Conditional directional score for the direction actually forecast."""
    p = np.asarray(probabilities, dtype=float)
    d = np.asarray(directions, dtype=int)
    if p.ndim != 2 or p.shape[1] != 3 or d.shape != (len(p),):
        raise ValueError("Directional confidence inputs must be aligned N x 3 probabilities and N directions")
    mass = p[:, 0] + p[:, 2]
    chosen = np.where(d > 0, p[:, 2], p[:, 0])
    return np.divide(chosen, mass, out=np.full(len(p), 0.5), where=mass > 0)


def _split_purged_policy_rows(policy_rows, horizon=2, min_rows=100):
    """Split policy data chronologically into calibrator-fit and threshold-selection rows."""
    rows = np.asarray(policy_rows, dtype=int)
    if (rows.ndim != 1 or len(rows) == 0 or np.any(np.diff(rows) <= 0)
            or int(horizon) < 1):
        raise ValueError("Policy rows must be a non-empty increasing index and horizon must be positive")
    split = len(rows) // 2
    fit_rows = rows[:max(0, split - int(horizon))]
    threshold_rows = rows[split:]
    if len(fit_rows) < int(min_rows) or len(threshold_rows) < int(min_rows):
        raise ValueError("Insufficient rows for purged confidence calibration and threshold selection")
    return fit_rows, threshold_rows


def _resolve_side_candidates(buy_passes, sell_passes):
    """Resolve independent BUY/SELL gates without treating a failed side as support for the other."""
    if bool(buy_passes) and bool(sell_passes):
        return "WAIT", "BOTH_SIDES_PASS_CONFLICT"
    if bool(buy_passes):
        return "BUY", None
    if bool(sell_passes):
        return "SELL", None
    return "WAIT", "NO_SIDE_PASSED"


def _fit_directional_confidence_calibrator(scores, correct, min_samples=100):
    """Map directional scores to empirical hit-rate estimates using development rows only."""
    from sklearn.isotonic import IsotonicRegression
    x = np.asarray(scores, dtype=float)
    y = np.asarray(correct, dtype=float)
    valid = np.isfinite(x) & np.isfinite(y) & (x >= 0) & (x <= 1) & np.isin(y, [0, 1])
    x, y = x[valid], y[valid]
    if len(x) < int(min_samples) or len(np.unique(x)) < 5 or len(np.unique(y)) < 2:
        return {"enabled": False, "reason": "insufficient_directional_calibration_evidence",
                "sample_size": int(len(x)), "min_samples": int(min_samples)}
    iso = IsotonicRegression(out_of_bounds="clip").fit(x, y)
    return {"enabled": True, "method": "isotonic_empirical_directional_hit_rate",
            "sample_size": int(len(x)), "min_samples": int(min_samples),
            "x": iso.X_thresholds_.astype(float).tolist(),
            "y": iso.y_thresholds_.astype(float).tolist(),
            "fit_scope": "development_policy_selection_rows_only"}


def _apply_directional_confidence_calibrator(scores, calibration):
    x = np.asarray(scores, dtype=float)
    if not calibration or not calibration.get("enabled"):
        return x
    return np.clip(np.interp(x, calibration["x"], calibration["y"]), 0.0, 1.0)


def _directional_calibration_diagnostics(confidence, directions, actual):
    confidence = np.asarray(confidence, dtype=float)
    directions = np.asarray(directions, dtype=int)
    actual = np.asarray(actual, dtype=int)
    valid = np.isfinite(confidence) & (directions != 0) & (actual != 0)
    confidence, directions, actual = confidence[valid], directions[valid], actual[valid]
    bins = []
    for lower in np.arange(0.5, 1.0, 0.1):
        upper = min(1.0, lower + 0.1)
        mask = (confidence >= lower) & ((confidence < upper) if upper < 1 else (confidence <= upper))
        if mask.any():
            wins = int((directions[mask] == actual[mask]).sum())
            n = int(mask.sum())
            bins.append({"lower": float(lower), "upper": float(upper), "count": n,
                         "mean_estimated_confidence": float(confidence[mask].mean()),
                         "observed_directional_accuracy_pct": float(100 * wins / n),
                         "wilson_95_pct": [float(100 * v) for v in wilson(wins, n)]})
    return {"rows": int(len(confidence)), "bins": bins,
            "interpretation": "Out-of-sample reliability check; estimates are not guarantees."}


def _opportunity_cadence(decisions, window_bars=2):
    """Measure non-overlapping opportunity windows without changing decisions."""
    values = np.asarray(decisions, dtype=int)
    if values.ndim != 1 or window_bars < 1:
        raise ValueError("Cadence requires one-dimensional decisions and positive window size")
    windows = [values[i:i + window_bars] for i in range(0, len(values), window_bars)
               if len(values[i:i + window_bars]) == window_bars]
    covered = sum(bool(np.any(window != 0)) for window in windows)
    return {
        "window_bars": int(window_bars),
        "complete_windows": int(len(windows)),
        "windows_with_at_least_one_signal": int(covered),
        "window_coverage_pct": float(100 * covered / len(windows)) if windows else 0.0,
        "signals": int(np.count_nonzero(values)),
        "target": "At least one opportunity per two completed M15 bars (30 minutes)",
        "guaranteed": False
    }


def _flex_policy(selection_probs, min_confidence=0.40, target_side_coverage=0.35,
                 min_directional_margin=0.015, min_rows=30):
    """Build a deliberately permissive, explicitly experimental policy from selection data only.

    The policy targets opportunity frequency, not profitability. It never reads locked-test
    labels/returns and is kept separate from the qualified threshold gate.
    """
    probs = np.asarray(selection_probs, dtype=float)
    if probs.ndim != 2 or probs.shape[1] != 3 or len(probs) < min_rows:
        return {"enabled": False, "reason": "insufficient_selection_rows",
                "thresholds": {"SELL": None, "BUY": None},
                "min_directional_margin": float(min_directional_margin)}
    if not (0.0 <= float(min_confidence) <= 1.0):
        raise ValueError("FLEX min_confidence must be between zero and one")
    if not (0.0 < float(target_side_coverage) <= 1.0):
        raise ValueError("FLEX target_side_coverage must be in (0, 1]")
    if not (0.0 <= float(min_directional_margin) < 1.0):
        raise ValueError("FLEX min_directional_margin must be in [0, 1)")
    if not np.isfinite(probs).all() or (probs < 0).any():
        raise ValueError("FLEX selection probabilities must be finite and non-negative")
    row_sums = probs.sum(axis=1, keepdims=True)
    if (row_sums <= 0).any():
        raise ValueError("FLEX selection probability rows must have positive sums")
    probs = probs / row_sums
    thresholds = {}
    for side, col in (("SELL", 0), ("BUY", 2)):
        # A lower confidence quantile deliberately increases experimental coverage.
        threshold = float(np.quantile(probs[:, col], 1.0 - target_side_coverage))
        thresholds[side] = round(max(float(min_confidence), threshold), 4)
    policy = {
        "enabled": True,
        "thresholds": thresholds,
        "min_directional_margin": float(min_directional_margin),
        "target_side_coverage": float(target_side_coverage),
        "selection_rows": int(len(probs)),
        "selection_only": True,
        "experimental": True
    }
    selected = np.array([_flex_decision(row, policy) for row in probs])
    policy["selection_signal_count"] = int(np.count_nonzero(selected != "WAIT"))
    policy["selection_signal_coverage_pct"] = float(100 * policy["selection_signal_count"] / len(selected))
    return policy


def _ensemble_vote_directions(member_probabilities, ensemble_probabilities):
    """Choose direction from the weighted ensemble probabilities.

    Member-level majority voting gives every model equal influence even when
    the training tournament assigned unequal weights. The weighted ensemble is
    the calibrated aggregate used for confidence and must also determine side.
    """
    ensemble = np.asarray(ensemble_probabilities, dtype=float)
    if ensemble.ndim != 2 or ensemble.shape[1] != 3:
        raise ValueError("ensemble probabilities must be an N x 3 matrix")
    if not np.isfinite(ensemble).all() or (ensemble < 0).any():
        raise ValueError("ensemble probabilities must be finite and non-negative")
    if not np.isfinite(ensemble.sum(axis=1)).all() or (ensemble.sum(axis=1) <= 0).any():
        raise ValueError("ensemble probability rows must have positive sums")
    if not isinstance(member_probabilities, dict) or not member_probabilities:
        raise ValueError("at least one active ensemble member is required")
    for name, raw in member_probabilities.items():
        p = np.asarray(raw, dtype=float)
        if p.shape != ensemble.shape or not np.isfinite(p).all() or (p < 0).any():
            raise ValueError(f"member {name} probabilities must be finite and aligned")
        if not np.isfinite(p.sum(axis=1)).all() or (p.sum(axis=1) <= 0).any():
            raise ValueError(f"member {name} probability rows must have positive sums")
    return np.where(ensemble[:, 2] >= ensemble[:, 0], 1, -1)


def _regime_ensemble_vote_directions(member_probabilities, regimes, weights_by_regime, ensemble_probabilities):
    """Choose direction from the regime-weighted ensemble, not equal member votes."""
    ensemble = np.asarray(ensemble_probabilities, dtype=float)
    regime_values = np.asarray(regimes)
    if ensemble.ndim != 2 or ensemble.shape[1] != 3 or regime_values.shape != (len(ensemble),):
        raise ValueError("Regime vote inputs must be aligned N x 3 probabilities and N regimes")
    if not np.isfinite(ensemble).all() or (ensemble < 0).any():
        raise ValueError("Ensemble probabilities must be finite and non-negative")
    if (ensemble.sum(axis=1) <= 0).any():
        raise ValueError("Ensemble probability rows must have positive sums")
    if not isinstance(member_probabilities, dict) or not member_probabilities:
        raise ValueError("Regime vote requires model probability matrices")
    names = list(member_probabilities)
    arrays = {name: np.asarray(value, dtype=float) for name, value in member_probabilities.items()}
    if any(value.shape != ensemble.shape or not np.isfinite(value).all()
           or (value < 0).any() or (value.sum(axis=1) <= 0).any()
           for value in arrays.values()):
        raise ValueError("Regime vote member probabilities must be finite and aligned")
    if not isinstance(weights_by_regime, dict) or "__GLOBAL__" not in weights_by_regime:
        raise KeyError("__GLOBAL__")
    for regime in regime_values:
        mapping = weights_by_regime.get(str(regime), weights_by_regime["__GLOBAL__"])
        if not isinstance(mapping, dict):
            raise ValueError("Every regime must have a model-weight mapping")
        active_weight = sum(float(mapping.get(name, 0.0)) for name in names)
        if not np.isfinite(active_weight) or active_weight <= 0:
            raise ValueError("Every regime must retain positive active model weight")
    return np.where(ensemble[:, 2] >= ensemble[:, 0], 1, -1)


def _flex_decision(probabilities, policy):
    """Return a permissive FLEX direction without changing QUALIFIED decisions."""
    p = np.asarray(probabilities, dtype=float)
    if p.shape != (3,) or not np.isfinite(p).all() or p.sum() <= 0:
        raise ValueError("FLEX requires three finite class probabilities")
    p = p / p.sum()
    if not policy or not policy.get("enabled"):
        return "WAIT"
    margin = float(policy.get("min_directional_margin", 0.015))
    thresholds = policy.get("thresholds", {})
    candidates = []
    if thresholds.get("SELL") is not None and p[0] >= thresholds["SELL"] and p[0] >= p[2] and p[0] - p[1] >= margin:
        candidates.append((float(p[0]), "SELL"))
    if thresholds.get("BUY") is not None and p[2] >= thresholds["BUY"] and p[2] >= p[0] and p[2] - p[1] >= margin:
        candidates.append((float(p[2]), "BUY"))
    if not candidates:
        return "WAIT"
    candidates.sort(reverse=True)
    return candidates[0][1]



def _specialist_feature_groups(feature_names):
    """Disjoint, auditable feature families for diagnostic specialist models."""
    groups = {
        "trend_momentum": [n for n in feature_names if
            n.startswith(("ret", "ema_", "momentum", "adx_", "plus_di_", "minus_di_", "regime_"))],
        "candlestick_patterns": [n for n in feature_names if n.startswith("candle_")],
        "market_structure": [n for n in feature_names if
            n.startswith(("structure_", "breakout_", "donchian_"))],
        "oscillators_volatility": [n for n in feature_names if
            n.startswith(("rsi", "stoch_", "macd_", "cci_", "ao_", "williams_", "bb_", "atr_", "realized_vol", "volatility_"))],
    }
    return {name: cols for name, cols in groups.items() if len(cols) >= 4}


def _specialist_tournament(data, y, returns, tr, ca, se, te, payout, seed=4103):
    """Compare feature-family specialists on calibration, selection and locked test.

    Specialists are diagnostic challengers only: they never alter the production
    ensemble, its thresholds, or signal decisions. Calibration is fitted on the
    calibration partition; selection and locked-test partitions are read-only.
    """
    from sklearn.isotonic import IsotonicRegression
    scorecard = {}
    for offset, (name, columns) in enumerate(_specialist_feature_groups(list(data.columns)).items()):
        model = make_pipeline(
            SimpleImputer(strategy="median"),
            HistGradientBoostingClassifier(
                max_iter=150, learning_rate=.04, max_leaf_nodes=11,
                l2_regularization=2.5, min_samples_leaf=20,
                random_state=seed + offset
            )
        )
        x = data[columns].to_numpy()
        model.fit(x[tr], y[tr])
        raw_cal = _align_proba(model, x[ca])
        maps = {}
        for k in range(3):
            truth = (y[ca] == CLASSES[k]).astype(int)
            if truth.min() == truth.max():
                maps[str(k)] = {"x": [0.0, 1.0], "y": [0.0, 1.0]}
            else:
                iso = IsotonicRegression(out_of_bounds="clip").fit(raw_cal[:, k], truth)
                maps[str(k)] = {"x": iso.X_thresholds_.tolist(), "y": iso.y_thresholds_.tolist()}

        def calibrated(rows):
            raw = _align_proba(model, x[rows])
            probs = np.column_stack([
                np.interp(raw[:, k], maps[str(k)]["x"], maps[str(k)]["y"])
                for k in range(3)
            ])
            probs = np.clip(probs, 1e-5, None)
            return probs / probs.sum(axis=1, keepdims=True)

        def classification_metrics(rows, probs):
            truth = y[rows] + 1
            predicted = probs.argmax(axis=1)
            directional_mask = y[rows] != 0
            directional_side = np.where(probs[:, 2] >= probs[:, 0], 1, -1)
            directional_accuracy = (
                float(100 * np.mean(directional_side[directional_mask] == y[rows][directional_mask]))
                if directional_mask.any() else None
            )
            base = _metrics(returns[rows], y[rows], probs, np.zeros(len(rows), dtype=int), payout)
            return {
                "rows": int(len(rows)),
                "argmax_accuracy_pct": float(100 * np.mean(predicted == truth)),
                "directional_accuracy_pct_excluding_neutral": directional_accuracy,
                "directional_rows": int(directional_mask.sum()),
                "directional_coverage_pct": float(100 * directional_mask.mean()),
                "brier_score": base["brier_score"],
                "log_loss": base["log_loss"],
                "expected_calibration_error_10bin": base["expected_calibration_error_10bin"]
            }

        selection_probs = calibrated(se)
        test_probs = calibrated(te)
        scorecard[name] = {
            "feature_count": len(columns),
            "features": columns,
            "selection": classification_metrics(se, selection_probs),
            "locked_test": classification_metrics(te, test_probs),
            "test_used_for_specialist_or_threshold_selection": False
        }
    return {
        "purpose": "Diagnostic specialist comparison; not deployed and not used to change ensemble weights or thresholds.",
        "selection_partition_only_for_challenger_review": True,
        "specialists": scorecard
    }

def _feature_quality_diagnostics(data, train_rows, correlation_limit=0.97, max_pairs=25):
    """Report weak/redundant features using training rows only."""
    x = data.iloc[np.asarray(train_rows, dtype=int)]
    rows = []
    for name in x.columns:
        values = pd.to_numeric(x[name], errors="coerce")
        finite = values.dropna()
        rows.append({
            "feature": str(name),
            "missing_pct_train": float(100 * values.isna().mean()),
            "unique_values_train": int(finite.nunique()),
            "std_train": float(finite.std()) if len(finite) > 1 else 0.0,
        })
    corr = x.corr(method="spearman").abs()
    pairs = []
    names = list(corr.columns)
    for i, left in enumerate(names):
        for right in names[i + 1:]:
            value = corr.loc[left, right]
            if pd.notna(value) and float(value) >= correlation_limit:
                pairs.append({"feature_a": str(left), "feature_b": str(right),
                              "absolute_spearman_correlation": float(value)})
    pairs.sort(key=lambda item: item["absolute_spearman_correlation"], reverse=True)
    return {
        "scope": "training_partition_only",
        "feature_count": int(len(x.columns)),
        "features": rows,
        "high_correlation_pairs": pairs[:max_pairs],
        "correlation_limit": float(correlation_limit),
        "note": "Diagnostics only; no feature is automatically removed."
    }


def _hard_negative_diagnostics(y, probabilities, timestamps=None, top_n=12):
    """Find confident directional errors on a development-only review slice."""
    truth = np.asarray(y, dtype=int)
    probs = np.asarray(probabilities, dtype=float)
    if truth.ndim != 1 or probs.shape != (len(truth), 3):
        raise ValueError("Hard-negative inputs must be aligned N labels and N x 3 probabilities")
    if not np.isfinite(probs).all() or (probs < 0).any() or not np.isin(truth, CLASSES).all():
        raise ValueError("Hard-negative inputs contain invalid labels or probabilities")
    probs = probs / probs.sum(axis=1, keepdims=True)
    predicted = np.where(probs[:, 2] >= probs[:, 0], 1, -1)
    confidence = np.maximum(probs[:, 0], probs[:, 2])
    wrong = (predicted != truth) & (truth != 0)
    # Neutral outcomes are also difficult for a directional policy, but are
    # counted separately rather than incorrectly labelled as directional losses.
    neutral_false_positives = truth == 0
    hard = wrong & (confidence >= 0.60)
    bins = {}
    for label, low, high in (("0.50-0.60", .50, .60), ("0.60-0.70", .60, .70),
                             ("0.70-0.80", .70, .80), ("0.80-1.00", .80, 1.01)):
        mask = wrong & (confidence >= low) & (confidence < high)
        bins[label] = int(mask.sum())
    examples = []
    order = np.flatnonzero(hard)
    order = order[np.argsort(-confidence[order], kind="stable")][:max(0, int(top_n))]
    for i in order:
        examples.append({
            "row": int(i),
            "timestamp": str(timestamps[i]) if timestamps is not None else None,
            "actual_class": int(truth[i]),
            "predicted_direction": "BUY" if predicted[i] == 1 else "SELL",
            "directional_confidence": float(confidence[i]),
            "p_sell": float(probs[i, 0]),
            "p_wait": float(probs[i, 1]),
            "p_buy": float(probs[i, 2])
        })
    return {
        "scope": "development_policy_selection_slice_only",
        "rows_reviewed": int(len(truth)),
        "directional_errors": int(wrong.sum()),
        "high_confidence_directional_errors_at_least_60pct": int(hard.sum()),
        "neutral_outcomes_with_directional_prediction": int(neutral_false_positives.sum()),
        "high_confidence_errors_by_confidence_band": bins,
        "examples": examples,
        "training_reweighting_applied": False,
        "note": "Review evidence only. These rows are not fed back into fitting or threshold tuning."
    }


def _directional_side_accuracy(actual_returns, decisions, side_code):
    """Report forced-direction accuracy for one emitted side, with sample and CI."""
    returns = np.asarray(actual_returns, dtype=float)
    decisions = np.asarray(decisions, dtype=int)
    if returns.ndim != 1 or decisions.ndim != 1 or len(returns) != len(decisions):
        raise ValueError("side accuracy inputs must be aligned one-dimensional arrays")
    if not np.isfinite(returns).all() or int(side_code) not in (-1, 1):
        raise ValueError("side accuracy inputs or side code are invalid")
    mask = decisions == int(side_code)
    signed = returns[mask] * int(side_code)
    wins = int((signed > 0).sum())
    losses = int((signed < 0).sum())
    ties = int((signed == 0).sum())
    decisive = wins + losses
    return {
        "signals": int(mask.sum()),
        "wins": wins,
        "losses": losses,
        "ties": ties,
        "decisive_outcomes": decisive,
        "accuracy_pct_excluding_ties": float(100 * wins / decisive) if decisive else None,
        "wilson_95_pct_excluding_ties": [float(100 * v) for v in wilson(wins, decisive)],
    }


def _validated_side_metrics(returns, y, probabilities, decisions, side_code, payout):
    """Validate one qualified direction on the untouched locked test only."""
    decisions = np.asarray(decisions, dtype=int)
    mask = decisions == int(side_code)
    if not mask.any():
        return {"validated": False, "signals": 0, "wins": 0, "losses": 0, "ties": 0,
                "validated_win_rate_pct": None, "observed_win_rate_pct": None,
                "wilson_95_pct_excluding_ties": [None, None],
                "expectancy_per_stake": None}
    metrics = _metrics(np.asarray(returns)[mask], np.asarray(y)[mask],
                       np.asarray(probabilities)[mask], decisions[mask], payout)
    lower = float(metrics["accuracy_wilson_95_pct_excluding_ties"][0])
    decided = int(metrics["wins"] + metrics["losses"])
    rate = metrics["accuracy_pct_excluding_ties"]
    validated = bool(metrics["signals"] >= 30 and decided >= 30 and rate is not None
                      and rate >= 60.0 and lower > 50.0
                      and metrics["expectancy_per_stake"] is not None
                      and float(metrics["expectancy_per_stake"]) > 0.0)
    return {"validated": validated, "signals": int(metrics["signals"]),
            "wins": int(metrics["wins"]), "losses": int(metrics["losses"]),
            "ties": int(metrics["ties"]),
            "validated_win_rate_pct": float(rate) if validated else None,
            "observed_win_rate_pct": float(rate) if rate is not None else None,
            "wilson_95_pct_excluding_ties": [None if x is None else float(x) for x in metrics["accuracy_wilson_95_pct_excluding_ties"]],
            "expectancy_per_stake": None if metrics["expectancy_per_stake"] is None else float(metrics["expectancy_per_stake"])}


def _decision_wait_reasons(direction, confidence, calibration, threshold_spec,
                           side_validation, data_health):
    """Explain every gate that can keep a directional forecast at WAIT."""
    reasons = []
    if not calibration.get("enabled", False):
        reasons.append("DIRECTIONAL_CONFIDENCE_NOT_CALIBRATED")
    if not threshold_spec:
        reasons.append("NO_QUALIFIED_CONFIDENCE_THRESHOLD")
    elif float(confidence) < float(threshold_spec["threshold"]):
        reasons.append("CALIBRATED_CONFIDENCE_BELOW_THRESHOLD")
    if not side_validation.get("validated", False):
        reasons.append("LOCKED_TEST_DIRECTION_NOT_VALIDATED")
    if not data_health.get("healthy", False):
        reasons.append("MARKET_DATA_INTEGRITY_FAILED")
    return reasons

def research(pair: str, candles: pd.DataFrame, payout: float, expiry_bars=1, neutral_move=0.0,
             output_dir="models_phoenix3", feed_type="UNSPECIFIED",
             execution_m1: pd.DataFrame | None = None,
             entry_lead_seconds=60, expiry_minutes=15,
             macro_releases: pd.DataFrame | None = None,
             macro_policy_rates: pd.DataFrame | None = None,
             macro_calendar: pd.DataFrame | None = None,
             macro_strict_pit=False):
    if pair not in SUPPORTED_PAIRS:
        raise ValueError("Unsupported pair " + pair + "; PHOENIX supports " + ", ".join(SUPPORTED_PAIRS))
    if expiry_bars != 1:
        raise ValueError("PHOENIX expiry is fixed to 15 minutes (one M15 bar)")
    if not np.isfinite(payout) or not 0 < payout <= 1:
        raise ValueError("payout must be supplied as a net return fraction in (0,1]")
    candles = candles.sort_index().copy()
    _validate_m15(candles)
    if not {"open", "high", "low", "close"}.issubset(candles.columns):
        raise ValueError("Input needs OHLC columns")
    from .features import make_features
    if execution_m1 is None:
        raise ValueError("M1 execution candles are required for the 60-second scheduled-entry / 15-minute expiry research")
    if entry_lead_seconds != 60 or expiry_minutes != 15:
        raise ValueError("PHOENIX schedule is fixed to 60-second entry lead and 15-minute expiry")
    f = make_features(candles, execution_m1=execution_m1)
    feature_columns = list(FEATURES)
    macro_supplied = any(x is not None for x in (macro_releases, macro_policy_rates, macro_calendar))
    macro_metadata = {"enabled": bool(macro_supplied), "strict_pit": bool(macro_strict_pit),
                      "provider_data_supplied": bool(macro_supplied),
                      "input_components": {
                          "releases": macro_releases is not None,
                          "policy_rates": macro_policy_rates is not None,
                          "calendar": macro_calendar is not None,
                      },
                      "training_status": "NOT_ENABLED" if not macro_supplied else "RESEARCH_TRAINING"}
    if macro_supplied:
        from .fundamentals import build_fundamental_features
        macro = build_fundamental_features(
            f.index, pair, macro_releases, macro_policy_rates, macro_calendar,
            strict_pit=macro_strict_pit,
        )
        if macro.columns.duplicated().any() or set(macro.columns) & set(f.columns):
            raise ValueError("Macro feature names collide with technical feature schema")
        f = pd.concat([f, macro], axis=1)
        feature_columns.extend(macro.columns.tolist())
        macro_metadata.update({
            "feature_count": int(len(macro.columns)),
            "feature_names": macro.columns.tolist(),
            "pit_provenance_complete": bool(macro["macro_pit_provenance_complete"].iloc[0] == 1.0) if len(macro) else False,
            "mean_data_coverage": float(macro["macro_data_coverage"].mean()) if len(macro) else 0.0,
            "strict_pit_required_for_promotion": True,
            "promotion_status": "NOT_PROMOTED_RESEARCH_ONLY",
        })
    labels, trade_returns = make_scheduled_labels(
        candles, execution_m1, entry_lead_seconds=entry_lead_seconds,
        expiry_minutes=expiry_minutes, neutral_move=neutral_move
    )
    data = f[feature_columns].replace([np.inf, -np.inf], np.nan)
    valid = labels.notna() & trade_returns.notna() & data.notna().all(axis=1)
    data, labels, trade_returns = data.loc[valid], labels.loc[valid].astype(int), trade_returns.loc[valid]
    # Purge two M15 bars because the label settles 16 minutes after the signal candle closes.
    parts = purged_partitions(len(data), 2, data.index)
    X, y, returns = data.to_numpy(), labels.to_numpy(), trade_returns.to_numpy()
    tr, ca, se, te = (parts[k] for k in ("train", "calibration", "selection", "test"))

    fitted = {}
    calibration_maps = {}
    from sklearn.isotonic import IsotonicRegression
    training_weights, hard_negative_training = _causal_hard_negative_sample_weights(X[tr], y[tr])
    weighted_estimators = []
    for name, model in _models().items():
        if _fit_with_sample_weights(model, X[tr], y[tr], training_weights):
            weighted_estimators.append(name)
        raw = _align_proba(model, X[ca])
        maps = {}
        for k in range(3):
            truth = (y[ca] == CLASSES[k]).astype(int)
            if truth.min() == truth.max():
                maps[str(k)] = {"x": [0.0, 1.0], "y": [0.0, 1.0]}
            else:
                iso = IsotonicRegression(out_of_bounds="clip").fit(raw[:, k], truth)
                maps[str(k)] = {"x": iso.X_thresholds_.tolist(), "y": iso.y_thresholds_.tolist()}
        calibration_maps[name] = maps
        fitted[name] = model

    # Keep model selection and trade-threshold selection on separate,
    # chronological slices of the development selection partition. Purge the
    # label horizon between them so candidate choice cannot reuse threshold rows.
    if len(se) < 60:
        raise ValueError("Insufficient selection rows for a purged model tournament")
    split = len(se) // 2
    tournament_rows = se[:max(0, split - 2)]
    policy_rows = se[split:]
    if len(tournament_rows) < 25 or len(policy_rows) < 30:
        raise ValueError("Insufficient rows after separating tournament and policy selection")

    def calibrated_model(name, rows):
        raw = _align_proba(fitted[name], X[rows])
        cp = np.zeros_like(raw)
        for k in range(3):
            m = calibration_maps[name][str(k)]
            cp[:, k] = np.interp(raw[:, k], m["x"], m["y"])
        cp = np.clip(cp, 1e-5, None)
        return cp / cp.sum(axis=1, keepdims=True)

    tournament_folds = [fold for fold in np.array_split(tournament_rows, 3) if len(fold)]
    if len(tournament_folds) != 3 or min(map(len, tournament_folds)) < 6:
        raise ValueError("Insufficient rows for three chronological tournament folds")
    tournament_scorecard = {}
    candidate_oof = {}
    common_fold_labels = None
    for name in fitted:
        walk = _walk_forward_candidate_score(
            X, y, tournament_folds, lambda name=name: _models()[name],
            return_oof=True
        )
        candidate_oof[name] = walk["fold_probabilities"]
        if common_fold_labels is None:
            common_fold_labels = walk["fold_labels"]
        directional_oof = _walk_forward_directional_metrics(
            walk["fold_probabilities"], walk["fold_labels"]
        )
        selective_oof = _walk_forward_selective_directional_metrics(
            walk["fold_probabilities"], walk["fold_labels"]
        )
        tournament_scorecard[name] = {
            "selection_log_loss": walk["robust_log_loss"],
            "directional_oof_diagnostics": directional_oof,
            "selective_directional_oof_diagnostics": selective_oof,
            "selection_mean_log_loss": walk["mean_log_loss"],
            "selection_log_loss_std": walk["std_log_loss"],
            "selection_fold_log_losses": walk["fold_log_losses"],
            "selection_fold_rows": walk["fold_rows"],
            "selection_brier_score": walk["mean_brier_score"],
            "selection_rows": int(len(tournament_rows)),
            "walk_forward_folds": int(len(tournament_folds)),
            "refit_before_each_fold": True,
            "selection_only": True
        }
    selected_model = _select_model_tournament_winner(tournament_scorecard)
    ensemble_selection = _select_ensemble_weights(candidate_oof, common_fold_labels)
    names = list(fitted)
    weights = np.array([ensemble_selection["weights"][name] for name in names], dtype=float)
    selected_model = ensemble_selection["best_single_model"]

    # Fit regime-specific expert weights only from the first two chronological
    # OOF folds; the third fold is a one-time retain/reject gate.
    from .regime_tournament import select_regime_experts
    from .intelligence import classify_regime
    trend_train_for_tournament = data["regime_trend_efficiency_20"].to_numpy(dtype=float)[tr]
    vol_train_for_tournament = data["realized_vol"].to_numpy(dtype=float)[tr]
    regime_edges = {
        "trend_low": float(np.quantile(trend_train_for_tournament, 1/3)),
        "trend_high": float(np.quantile(trend_train_for_tournament, 2/3)),
        "vol_low": float(np.quantile(vol_train_for_tournament, 1/3)),
        "vol_high": float(np.quantile(vol_train_for_tournament, 2/3)),
    }
    for low_key, high_key in (("trend_low", "trend_high"), ("vol_low", "vol_high")):
        if regime_edges[low_key] >= regime_edges[high_key]:
            epsilon = max(abs(regime_edges[low_key]) * 1e-9, 1e-12)
            regime_edges[low_key] -= epsilon
            regime_edges[high_key] += epsilon
    def regime_for_rows(rows):
        return np.asarray([
            classify_regime(
                trend_efficiency=float(data["regime_trend_efficiency_20"].iloc[i]),
                realized_volatility=float(data["realized_vol"].iloc[i]),
                trend_low=regime_edges["trend_low"], trend_high=regime_edges["trend_high"],
                volatility_low=regime_edges["vol_low"], volatility_high=regime_edges["vol_high"],
            ) for i in rows
        ], dtype=str)
    fold_regimes = [regime_for_rows(fold) for fold in tournament_folds]
    regime_tournament = select_regime_experts(
        candidate_oof, common_fold_labels, fold_regimes,
        ensemble_selection["weights"], min_regime_rows=60,
        prior_strength=250.0, temperature=0.15, min_improvement=0.002,
    )
    regime_weights_by_regime = regime_tournament["weights_by_regime"]
    regime_tournament["regime_boundaries_training_only"] = regime_edges

    def calibrated_ensemble(rows):
        from .regime_ensemble import apply_regime_weights
        member_probabilities = {name: calibrated_model(name, rows) for name in names}
        return apply_regime_weights(
            member_probabilities, regime_for_rows(rows), regime_weights_by_regime
        )

    # Fit directional calibration on an earlier policy slice, then choose
    # side thresholds on a later, purged slice. Reusing the same outcomes for
    # both steps would make the calibrated hit rates and thresholds optimistic.
    confidence_fit_rows, threshold_selection_rows = _split_purged_policy_rows(
        policy_rows, horizon=2, min_rows=10
    )
    confidence_fit_probs = calibrated_ensemble(confidence_fit_rows)
    confidence_fit_members = {
        name: calibrated_model(name, confidence_fit_rows) for name in names
    }
    confidence_fit_directions = _regime_ensemble_vote_directions(
        confidence_fit_members, regime_for_rows(confidence_fit_rows),
        regime_weights_by_regime, confidence_fit_probs
    )
    confidence_fit_actual = np.sign(returns[confidence_fit_rows]).astype(int)
    confidence_fit_scores = _directional_score(confidence_fit_probs, confidence_fit_directions)
    decisive_fit = confidence_fit_actual != 0
    confidence_calibration = _fit_directional_confidence_calibrator(
        confidence_fit_scores[decisive_fit],
        (confidence_fit_directions[decisive_fit] == confidence_fit_actual[decisive_fit]).astype(int),
    )

    threshold_probs = calibrated_ensemble(threshold_selection_rows)
    threshold_members = {
        name: calibrated_model(name, threshold_selection_rows) for name in names
    }
    threshold_directions = _regime_ensemble_vote_directions(
        threshold_members, regime_for_rows(threshold_selection_rows),
        regime_weights_by_regime, threshold_probs
    )
    threshold_actual = np.sign(returns[threshold_selection_rows]).astype(int)
    threshold_scores = _directional_score(threshold_probs, threshold_directions)
    calibrated_threshold_confidence = _apply_directional_confidence_calibrator(
        threshold_scores, confidence_calibration
    )

    break_even = 1 / (1 + payout)
    directional_side_calibrations = {}
    thresholds = {}
    for side, side_code in (("SELL", -1), ("BUY", 1)):
        fit_side_scores = _directional_score(
            confidence_fit_probs, np.full(len(confidence_fit_probs), side_code, dtype=int)
        )
        fit_side_correct = (confidence_fit_actual == side_code).astype(int)
        side_calibration = _fit_directional_confidence_calibrator(
            fit_side_scores[decisive_fit], fit_side_correct[decisive_fit]
        )
        side_calibration["fit_rows"] = int(decisive_fit.sum())
        side_calibration["threshold_selection_rows"] = int(len(threshold_selection_rows))
        side_calibration["purged_rows_between_slices"] = 2
        directional_side_calibrations[side] = side_calibration

        best = None
        if side_calibration.get("enabled"):
            threshold_side_scores = _directional_score(
                threshold_probs, np.full(len(threshold_probs), side_code, dtype=int)
            )
            threshold_side_confidence = _apply_directional_confidence_calibrator(
                threshold_side_scores, side_calibration
            )
            for threshold in np.arange(max(.50, break_even), .996, .005):
                mask = threshold_side_confidence >= threshold
                n = int(mask.sum())
                if n < 30:
                    continue
                signed = returns[threshold_selection_rows][mask] * side_code
                wins = int((signed > 0).sum())
                losses = int((signed < 0).sum())
                decided = wins + losses
                if decided < 30:
                    continue
                lower = wilson(wins, decided)[0]
                rate = wins / decided if decided else 0.0
                profit = wins * payout - losses
                ev = profit / n
                if (rate >= 0.60 and ev > 0 and lower > 0.50
                        and (best is None or ev > best["ev"])):
                    best = {"threshold": round(float(threshold), 3), "ev": float(ev),
                            "n": n, "wins": wins, "losses": losses,
                            "observed_win_rate_pct": float(100 * rate),
                            "wilson_low": float(lower)}
        thresholds[side] = best

    confidence_calibration["fit_rows"] = int(len(confidence_fit_rows))
    confidence_calibration["threshold_selection_rows"] = int(len(threshold_selection_rows))
    confidence_calibration["purged_rows_between_slices"] = 2
    confidence_calibration["thresholds_selected_on_separate_chronological_slice"] = True
    flex_policy = _flex_policy(threshold_probs)
    test_probs = calibrated_ensemble(te)
    flex_decisions = np.array([_flex_decision(row, flex_policy) for row in test_probs])
    flex_codes = np.where(flex_decisions == "BUY", 1, np.where(flex_decisions == "SELL", -1, 0))
    # Backtest the exact live direction rule: active-member majority vote,
    # with weighted ensemble probability as the tie-breaker.
    # This guarantees forecast coverage, not accuracy or profitability.
    test_member_probabilities = {
        name: calibrated_model(name, te) for name in names
    }
    test_regimes_for_votes = regime_for_rows(te)
    forced_direction_codes = _regime_ensemble_vote_directions(
        test_member_probabilities, test_regimes_for_votes,
        regime_weights_by_regime, test_probs
    )
    test_directional_scores = _directional_score(test_probs, forced_direction_codes)
    test_directional_confidence = _apply_directional_confidence_calibrator(
        test_directional_scores, confidence_calibration
    )
    decision = np.zeros(len(te), dtype=int)
    for side, side_code in (("SELL", -1), ("BUY", 1)):
        spec = thresholds.get(side)
        if spec:
            mask = ((forced_direction_codes == side_code)
                    & (test_directional_confidence >= spec["threshold"]))
            decision[mask] = side_code

    specialist_tournament = _specialist_tournament(data, y, returns, tr, ca, se, te, payout)
    analyst_strategy_tournament = analyst_strategy_tournament_fn(data, returns, policy_rows, te, payout)
    # Fit regime boundaries on training rows only; later partitions never affect cutoffs.
    trend_train = data["regime_trend_efficiency_20"].to_numpy(dtype=float)[tr]
    vol_train = data["realized_vol"].to_numpy(dtype=float)[tr]
    if not np.isfinite(trend_train).all() or not np.isfinite(vol_train).all():
        raise ValueError("Training regime features contain non-finite values")
    trend_low, trend_high = np.quantile(trend_train, [1/3, 2/3])
    volatility_low, volatility_high = np.quantile(vol_train, [1/3, 2/3])
    # Degenerate training samples (e.g. flat synthetic fixtures) have no
    # separable tertiles. Expand by a tiny deterministic epsilon so such rows
    # classify as mixed/normal rather than crashing or inventing a trend.
    if trend_low >= trend_high:
        eps = max(abs(float(trend_low)) * 1e-9, 1e-12)
        trend_low, trend_high = float(trend_low) - eps, float(trend_high) + eps
    if volatility_low >= volatility_high:
        eps = max(abs(float(volatility_low)) * 1e-9, 1e-12)
        volatility_low, volatility_high = float(volatility_low) - eps, float(volatility_high) + eps
    market_regime_cutoffs = {
        "method": "training_partition_tertiles_only",
        "trend_efficiency_low": float(trend_low),
        "trend_efficiency_high": float(trend_high),
        "realized_volatility_low": float(volatility_low),
        "realized_volatility_high": float(volatility_high),
        "training_rows": int(len(tr)),
    }
    # Locked-test regime and UTC-hour breakdowns are descriptive only. They
    # are never fed back into feature, threshold, or model selection.
    from .intelligence import classify_regime
    test_regimes = [
        classify_regime(
            trend_efficiency=float(data["regime_trend_efficiency_20"].iloc[i]),
            realized_volatility=float(data["realized_vol"].iloc[i]),
            trend_low=float(market_regime_cutoffs["trend_efficiency_low"]),
            trend_high=float(market_regime_cutoffs["trend_efficiency_high"]),
            volatility_low=float(market_regime_cutoffs["realized_volatility_low"]),
            volatility_high=float(market_regime_cutoffs["realized_volatility_high"]),
        )
        for i in te
    ]
    market_regime_diagnostics = {}
    for regime_name in sorted(set(test_regimes)):
        mask = np.asarray([value == regime_name for value in test_regimes], dtype=bool)
        market_regime_diagnostics[regime_name] = {
            "rows": int(mask.sum()),
            "forced_direction": _metrics(returns[te][mask], y[te][mask],
                test_probs[mask], forced_direction_codes[mask], payout),
            "qualified": _metrics(returns[te][mask], y[te][mask],
                test_probs[mask], decision[mask], payout),
            "descriptive_only": True,
        }
    time_of_day_metrics = {}
    test_hours = pd.DatetimeIndex(data.index[te]).hour
    for start_hour in range(0, 24, 4):
        mask = (test_hours >= start_hour) & (test_hours < start_hour + 4)
        if not mask.any():
            continue
        time_of_day_metrics[f"UTC_{start_hour:02d}_{start_hour+3:02d}"] = {
            "rows": int(mask.sum()),
            "forced_direction": _metrics(returns[te][mask], y[te][mask],
                test_probs[mask], forced_direction_codes[mask], payout),
            "qualified": _metrics(returns[te][mask], y[te][mask],
                test_probs[mask], decision[mask], payout),
            "descriptive_only": True,
        }
    qualified_side_validation = {
        side: _validated_side_metrics(returns[te], y[te], test_probs, decision, code, payout)
        for side, code in (("SELL", -1), ("BUY", 1))
    }
    directional_confidence_test_diagnostics = _directional_calibration_diagnostics(
        test_directional_confidence, forced_direction_codes, np.sign(returns[te]).astype(int)
    )
    # Per-candidate locked-test diagnostics are reported only after all
    # selection decisions are frozen. They never feed back into training,
    # weighting, threshold selection, or model promotion.
    locked_test_candidate_metrics = {}
    test_truth_index = y[te] + 1
    test_rows = np.arange(len(te))
    one_hot_truth = np.eye(3)[test_truth_index]
    for name in names:
        candidate_probs = calibrated_model(name, te)
        candidate_choice = np.argmax(candidate_probs, axis=1)
        candidate_direction = CLASSES[candidate_choice]
        actual_direction = np.sign(returns[te]).astype(int)
        directional_mask = candidate_direction != 0
        decisive_mask = directional_mask & (actual_direction != 0)
        wins = int((candidate_direction[decisive_mask] == actual_direction[decisive_mask]).sum())
        losses = int(decisive_mask.sum() - wins)
        ties = int((directional_mask & (actual_direction == 0)).sum())
        lower, upper = wilson(wins, wins + losses) if wins + losses else (None, None)
        locked_test_candidate_metrics[name] = {
            "rows": int(len(te)),
            "multiclass_log_loss": float(-np.mean(np.log(np.clip(
                candidate_probs[test_rows, test_truth_index], 1e-12, 1.0
            )))),
            "multiclass_brier_score": float(np.mean(np.sum(
                (candidate_probs - one_hot_truth) ** 2, axis=1
            ))),
            "argmax_accuracy_pct": float(100 * np.mean(candidate_choice == test_truth_index)),
            "directional_coverage_pct": float(100 * directional_mask.mean()),
            "directional_signals": int(directional_mask.sum()),
            "directional_wins": wins,
            "directional_losses": losses,
            "directional_ties": ties,
            "directional_win_rate_pct_excluding_ties": (
                float(100 * wins / (wins + losses)) if wins + losses else None
            ),
            "directional_win_rate_wilson_95_pct": (
                [float(100 * lower), float(100 * upper)] if lower is not None else None
            ),
            "descriptive_locked_test_only": True,
        }
    non_temporal_candidates = [n for n in names if n != "temporal_window_mlp"]
    if "temporal_window_mlp" in locked_test_candidate_metrics and non_temporal_candidates:
        non_temporal_champion = min(
            non_temporal_candidates,
            key=lambda n: tournament_scorecard[n]["selection_log_loss"],
        )
        temporal_challenger_comparison = {
            "temporal_model": "temporal_window_mlp",
            "comparison_champion": non_temporal_champion,
            "champion_chosen_on": "chronological_development_oof_only",
            "locked_test_rows": int(len(te)),
            "temporal_log_loss_minus_champion": float(
                locked_test_candidate_metrics["temporal_window_mlp"]["multiclass_log_loss"]
                - locked_test_candidate_metrics[non_temporal_champion]["multiclass_log_loss"]
            ),
            "temporal_brier_minus_champion": float(
                locked_test_candidate_metrics["temporal_window_mlp"]["multiclass_brier_score"]
                - locked_test_candidate_metrics[non_temporal_champion]["multiclass_brier_score"]
            ),
            "locked_test_used_for_selection_or_promotion": False,
            "promotion_status": "NOT_PROMOTED_RESEARCH_ONLY",
        }
    else:
        temporal_challenger_comparison = {
            "temporal_model": "temporal_window_mlp",
            "status": "NOT_PRESENT_IN_INJECTED_TEST_MODEL_SET",
            "locked_test_used_for_selection_or_promotion": False,
            "promotion_status": "NOT_PROMOTED_RESEARCH_ONLY",
        }
    report = {
        "version": "4.2.0",
        "pair": pair,
        "feed_type": feed_type,
        "execution": "signal after completed M15 close; entry at M1 open exactly 60 seconds later; settle at M1 close exactly 15 minutes after entry",
        "entry_lead_seconds": entry_lead_seconds,
        "expiry_minutes": expiry_minutes,
        "expiry_bars": expiry_bars,
        "payout_net": payout,
        "payout_assumption": "Research assumption only; not a verified live Pocket Option quote.",
        "break_even_probability": break_even,
        "qualified_selection_gate": {
            "minimum_signals": 30,
            "minimum_non_tie_outcomes": 30,
            "minimum_observed_win_rate": 0.60,
            "minimum_wilson_95_lower_bound": 0.50,
            "requires_positive_selection_expectancy": True,
            "selection_only": True,
            "locked_test_used_for_selection": False
        },
        "features": feature_columns,
        "fundamental_intelligence": macro_metadata,
        "class_order": ["SELL", "WAIT", "BUY"],
        "data_start": str(data.index[0]),
        "data_end": str(data.index[-1]),
        "rows_total": int(len(data)),
        "partition_rows": {key: int(len(value)) for key, value in parts.items()},
        "class_counts": {str(int(k)): int(v) for k, v in zip(*np.unique(y, return_counts=True))},
        "random_seed": 41,
        "ensemble_weights": dict(zip(names, map(float, weights))),
        "regime_tournament": regime_tournament,
        "locked_test_candidate_metrics": locked_test_candidate_metrics,
        "temporal_challenger_comparison": temporal_challenger_comparison,
        "regime_weights_by_regime": regime_weights_by_regime,
        "model_tournament": {
            "selection_method": "three-fold expanding-window calibrated log loss with instability penalty; forced-direction OOF diagnostics reported separately",
            "candidate_selection_rows": int(len(tournament_rows)),
            "policy_threshold_selection_rows": int(len(policy_rows)),
            "purged_rows_between_slices": int(split - len(tournament_rows)),
            "selected_model": selected_model,
            "ensemble_selection": ensemble_selection,
            "candidates": tournament_scorecard,
            "locked_test_used_for_selection": False
        },
        "specialist_tournament": specialist_tournament,
        "human_style_analyst_benchmarks": analyst_strategy_tournament,
        "market_regime_cutoffs": market_regime_cutoffs,
        "thresholds": thresholds,
        "qualified_side_validation": qualified_side_validation,
        "directional_confidence_calibration": confidence_calibration,
        "directional_side_calibrations": directional_side_calibrations,
        "directional_confidence_locked_test_diagnostics": directional_confidence_test_diagnostics,
        "flex_policy": flex_policy,
        "flex_test": _metrics(returns[te], y[te], test_probs, flex_codes, payout),
        "flex_cadence_30m": _opportunity_cadence(flex_codes, window_bars=2),
        "qualified_cadence_30m": _opportunity_cadence(decision, window_bars=2),
        "calibration_maps": calibration_maps,
        "locked_month": data.index[te[0]].strftime("%Y-%m"),
        "test_start": str(data.index[te[0]]),
        "test_end": str(data.index[te[-1]]),
        "test_used_for_training_or_selection": False,
        "regime_metrics": {},
        "market_regime_diagnostics": market_regime_diagnostics,
        "time_of_day_metrics": time_of_day_metrics,
        "test": _metrics(returns[te], y[te], test_probs, decision, payout),
        "forced_direction_test": _metrics(returns[te], y[te], test_probs, forced_direction_codes, payout),
        "forced_direction_side_accuracy": {
            "SELL": _directional_side_accuracy(returns[te], forced_direction_codes, -1),
            "BUY": _directional_side_accuracy(returns[te], forced_direction_codes, 1),
        },
        "forced_direction_policy": "Weighted regime ensemble p_buy versus p_sell; member vote share is diagnostic only; confidence is separate.",
        "forced_direction_active_members_by_regime": {
            str(regime): sorted(name for name, weight in mapping.items() if float(weight) > 0)
            for regime, mapping in regime_weights_by_regime.items()
        },
        "payout_sensitivity": payout_sensitivity(returns[te], decision),
        "frequency_matched_random_baseline": frequency_matched_random(returns[te], decision, payout),
        "forced_direction_random_baseline": frequency_matched_random(
            returns[te], forced_direction_codes, payout
        ),
        "momentum_baseline": momentum_baseline(
            data["ret8"].to_numpy()[se], returns[se],
            data["ret8"].to_numpy()[te], returns[te], payout
        ),
        "warning": "Feed-specific research only; excludes broker spread, execution delay and slippage unless present in source data. Not a guarantee."
    }
    test_volatility = data["realized_vol"].to_numpy()[te]
    vol_cuts = np.quantile(test_volatility, [1/3, 2/3])
    vol_regimes = np.where(test_volatility <= vol_cuts[0], "low",
                   np.where(test_volatility <= vol_cuts[1], "medium", "high"))
    for regime in ("low", "medium", "high"):
        mask = vol_regimes == regime
        report["regime_metrics"][regime] = _metrics(
            returns[te][mask], y[te][mask], test_probs[mask], decision[mask], payout
        )

    # Diagnostic trend-strength slices expose where directional performance
    # changes without allowing locked-test regimes to alter model selection.
    trend_efficiency = data["regime_trend_efficiency_20"].to_numpy(dtype=float)[te]
    if not np.isfinite(trend_efficiency).all():
        raise ValueError("Locked-test trend regime feature contains non-finite values")
    trend_order = np.argsort(trend_efficiency, kind="stable")
    trend_groups = np.array_split(trend_order, 3)
    report["trend_regime_metrics"] = {}
    for regime, positions in zip(("low_trend", "medium_trend", "high_trend"), trend_groups):
        mask = np.zeros(len(te), dtype=bool)
        mask[positions] = True
        report["trend_regime_metrics"][regime] = _metrics(
            returns[te][mask], y[te][mask], test_probs[mask], decision[mask], payout
        )
    # A joint trend/volatility grid exposes interactions hidden by one-dimensional
    # slices. It is strictly descriptive and remains isolated from selection.
    trend_values = data["regime_trend_efficiency_20"].to_numpy(dtype=float)[te]
    vol_values = data["realized_vol"].to_numpy(dtype=float)[te]
    trend_edges = np.quantile(trend_values, [1/3, 2/3])
    vol_edges = np.quantile(vol_values, [1/3, 2/3])
    trend_bins = np.digitize(trend_values, trend_edges, right=True)
    vol_bins = np.digitize(vol_values, vol_edges, right=True)
    report["joint_regime_metrics"] = {}
    for ti, trend_name in enumerate(("low_trend", "medium_trend", "high_trend")):
        for vi, vol_name in enumerate(("low_volatility", "medium_volatility", "high_volatility")):
            mask = (trend_bins == ti) & (vol_bins == vi)
            key = f"{trend_name}__{vol_name}"
            report["joint_regime_metrics"][key] = {
                "rows": int(mask.sum()),
                "metrics": _metrics(returns[te][mask], y[te][mask],
                                    test_probs[mask], decision[mask], payout) if mask.any() else None
            }
    report["feature_quality_diagnostics"] = _feature_quality_diagnostics(data, tr)
    report["hard_negative_training"] = {**hard_negative_training, "weighted_estimators": weighted_estimators}
    report["hard_negative_review"] = _hard_negative_diagnostics(
        y[threshold_selection_rows], threshold_probs,
        timestamps=data.index[threshold_selection_rows]
    )
    report["regime_diagnostics_note"] = (
        "Volatility and trend-strength slices are descriptive locked-test diagnostics only; "
        "they are not used to select models, tune thresholds, or claim future performance."
    )
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    artifact_hashes = {}
    for name, model in fitted.items():
        artifact_path = out / f"{pair}_{name}.joblib"
        dump(model, artifact_path)
        artifact_hashes[name] = _artifact_sha256(artifact_path)
    report["artifact_sha256"] = artifact_hashes
    (out / f"{pair}_report.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    pd.DataFrame({
        "timestamp": data.index[te].astype(str), "actual_class": y[te],
        "actual_return_entry_next_open_to_expiry_close": returns[te],
        "p_sell": test_probs[:, 0], "p_wait": test_probs[:, 1], "p_buy": test_probs[:, 2],
        "decision": decision, "flex_decision": flex_codes,
        "forced_direction_decision": forced_direction_codes
    }).to_csv(out / f"{pair}_oos.csv", index=False)
    return report


def predict_latest(pair: str, candles: pd.DataFrame, model_dir="models_phoenix3", expected_feed_type=None, execution_m1: pd.DataFrame | None = None,
                   macro_releases: pd.DataFrame | None = None,
                   macro_policy_rates: pd.DataFrame | None = None,
                   macro_calendar: pd.DataFrame | None = None):
    """Return a calibrated shadow signal. WAIT when no validated threshold exists."""
    from joblib import load
    from .features import make_features
    if pair not in SUPPORTED_PAIRS:
        raise ValueError("Unsupported pair " + pair + "; PHOENIX supports " + ", ".join(SUPPORTED_PAIRS))
    candles = candles.sort_index().copy()
    _validate_m15(candles)
    root = Path(model_dir)
    report = json.loads((root / f"{pair}_report.json").read_text())
    if report.get("pair") != pair or report.get("expiry_bars") != 1:
        raise ValueError("Model report does not match requested pair / 15-minute scope")
    if report.get("entry_lead_seconds") != 60 or report.get("expiry_minutes") != 15:
        raise ValueError("Model report does not match the 60-second entry / 15-minute expiry schedule")
    if not expected_feed_type or report.get("feed_type") != expected_feed_type:
        raise ValueError("Model/feed identity mismatch; inference is blocked until exact feed provenance matches")
    if report.get("features") != FEATURES:
        raise ValueError("Model feature schema mismatch; retrain artifacts before inference")
    if execution_m1 is None:
        raise ValueError("M1 execution candles are required for feed-consistent microstructure inference")
    expected_features = report.get("features")
    if not isinstance(expected_features, list) or not expected_features:
        raise ValueError("Model report has no explicit feature schema")
    f = make_features(candles, execution_m1=execution_m1)
    macro_columns = [name for name in expected_features if str(name).startswith("macro_")]
    if macro_columns:
        if not any(v is not None for v in (macro_releases, macro_policy_rates, macro_calendar)):
            raise ValueError("This model requires point-in-time macro archives; inference is blocked without them")
        required_components = report.get("fundamental_intelligence", {}).get("input_components", {})
        supplied_components = {
            "releases": macro_releases is not None,
            "policy_rates": macro_policy_rates is not None,
            "calendar": macro_calendar is not None,
        }
        missing_components = [k for k, required in required_components.items()
                              if required and not supplied_components.get(k, False)]
        if missing_components:
            raise ValueError(f"Macro model archive components missing at inference: {missing_components}")
        from .fundamentals import build_fundamental_features
        macro = build_fundamental_features(
            f.index, pair, macro_releases, macro_policy_rates, macro_calendar,
            strict_pit=bool(report.get("fundamental_intelligence", {}).get("strict_pit", False)),
        )
        f = pd.concat([f, macro], axis=1)
    missing_features = set(expected_features) - set(f.columns)
    if missing_features:
        raise ValueError(f"Required model features unavailable: {sorted(missing_features)}")
    f = f.dropna(subset=expected_features)
    if f.empty:
        raise ValueError("No complete feature row available")
    x = f[expected_features].iloc[[-1]].to_numpy()
    model_weights = report.get("ensemble_weights")
    if not isinstance(model_weights, dict) or not model_weights:
        raise ValueError("Model report has no valid ensemble weights")
    try:
        weight_values = {str(name): float(weight) for name, weight in model_weights.items()}
    except (TypeError, ValueError) as exc:
        raise ValueError("Model ensemble weights must be finite non-negative numbers") from exc
    if (not all(np.isfinite(weight) and weight >= 0 for weight in weight_values.values())
            or not np.isclose(sum(weight_values.values()), 1.0, atol=1e-6)):
        raise ValueError("Model ensemble weights must be non-negative and sum to one")
    # Zero-weight challengers must not vote on the forecast: only the active
    # champion contributes probabilities, directional consensus and confidence.
    names = list(weight_values)
    calibrated_members = {}
    for name in names:
        artifact_path = root / f"{pair}_{name}.joblib"
        _verify_artifact(artifact_path, report.get("artifact_sha256", {}).get(name))
        model = load(artifact_path)
        raw = _align_proba(model, x)[0]
        cp = np.array([
            np.interp(raw[k], report["calibration_maps"][name][str(k)]["x"],
                      report["calibration_maps"][name][str(k)]["y"])
            for k in range(3)
        ])
        cp = np.clip(cp, 1e-5, None)
        cp /= cp.sum()
        calibrated_members[name] = cp
    latest_features = f.iloc[-1]
    regime_cutoffs = report.get("market_regime_cutoffs")
    if not isinstance(regime_cutoffs, dict) or regime_cutoffs.get("method") != "training_partition_tertiles_only":
        raise ValueError("Model report is missing training-only market regime cutoffs")
    from .intelligence import classify_regime
    regime = classify_regime(
        trend_efficiency=float(latest_features["regime_trend_efficiency_20"]),
        realized_volatility=float(latest_features["realized_vol"]),
        trend_low=float(regime_cutoffs["trend_efficiency_low"]),
        trend_high=float(regime_cutoffs["trend_efficiency_high"]),
        volatility_low=float(regime_cutoffs["realized_volatility_low"]),
        volatility_high=float(regime_cutoffs["realized_volatility_high"]),
    )
    from .regime_ensemble import apply_regime_weights
    regime_maps = report.get("regime_weights_by_regime")
    if isinstance(regime_maps, dict) and "__GLOBAL__" in regime_maps:
        p = apply_regime_weights(
            {name: cp.reshape(1, 3) for name, cp in calibrated_members.items()},
            np.asarray([regime]), regime_maps,
        )[0]
        effective_weights = regime_maps.get(regime, regime_maps["__GLOBAL__"])
    else:
        p = sum(weight_values[name] * calibrated_members[name] for name in names)
        effective_weights = weight_values
    active_members = {name: cp for name, cp in calibrated_members.items()
                      if float(effective_weights.get(name, 0.0)) > 0}
    flex_decision = _flex_decision(p, report.get("flex_policy"))
    # The weighted/regime-weighted ensemble is the single source of truth
    # for direction. Equal member voting would silently discard learned weights.
    ensemble_member_votes = {
        name: ("BUY" if cp[2] >= cp[0] else "SELL")
        for name, cp in active_members.items()
    }
    directional_forecast = "BUY" if p[2] >= p[0] else "SELL"
    total_active_weight = sum(float(effective_weights.get(name, 0.0))
                              for name in active_members)
    if total_active_weight <= 0:
        raise ValueError("Active ensemble members have no positive effective weight")
    directional_support_weight = sum(
        float(effective_weights.get(name, 0.0))
        for name, vote in ensemble_member_votes.items()
        if vote == directional_forecast
    )
    directional_mass = float(p[0] + p[2])
    directional_code = 1 if directional_forecast == "BUY" else -1
    raw_directional_score = float(_directional_score(
        p.reshape(1, 3), np.asarray([directional_code])
    )[0])
    confidence_calibration = report.get("directional_confidence_calibration", {})
    directional_confidence = float(_apply_directional_confidence_calibrator(
        np.asarray([raw_directional_score]), confidence_calibration
    )[0])
    consensus_pct = float(100 * directional_support_weight / total_active_weight)
    buy_votes = sum(vote == "BUY" for vote in ensemble_member_votes.values())
    sell_votes = sum(vote == "SELL" for vote in ensemble_member_votes.values())

    side_calibrations = report.get("directional_side_calibrations")
    if not isinstance(side_calibrations, dict) or not {"BUY", "SELL"}.issubset(side_calibrations):
        raise ValueError("Model report lacks independent BUY/SELL confidence calibration; retrain required")
    side_analysis = {}
    side_passes = {}
    for side, side_code in (("BUY", 1), ("SELL", -1)):
        calibration = side_calibrations.get(side, {})
        side_score = float(_directional_score(
            p.reshape(1, 3), np.asarray([side_code])
        )[0])
        side_confidence = float(_apply_directional_confidence_calibrator(
            np.asarray([side_score]), calibration
        )[0])
        side_spec = report.get("thresholds", {}).get(side)
        side_validation_record = report.get("qualified_side_validation", {}).get(side, {})
        confidence_passes = bool(
            calibration.get("enabled") and side_spec
            and side_confidence >= float(side_spec["threshold"])
        )
        validation_passes = bool(side_validation_record.get("validated", False))
        side_passes[side] = bool(confidence_passes and validation_passes)
        side_analysis[side] = {
            "calibrated_hit_rate_estimate_pct": round(100 * side_confidence, 2),
            "required_threshold_pct": round(100 * float(side_spec["threshold"]), 2) if side_spec else None,
            "confidence_passes": confidence_passes,
            "locked_test_validation_passes": validation_passes,
            "passed": side_passes[side],
        }
    confidence_calibration = side_calibrations[directional_forecast]
    directional_confidence = side_analysis[directional_forecast]["calibrated_hit_rate_estimate_pct"] / 100.0
    qualified_decision, side_conflict = _resolve_side_candidates(
        side_passes["BUY"], side_passes["SELL"]
    )
    decision = qualified_decision
    confidence_side = decision if decision in ("BUY", "SELL") else directional_forecast
    confidence_calibration = side_calibrations[confidence_side]
    directional_confidence = side_analysis[confidence_side]["calibrated_hit_rate_estimate_pct"] / 100.0
    side_validation = report.get("qualified_side_validation", {}).get(decision, {}) if decision != "WAIT" else {}
    spec = report.get("thresholds", {}).get(
        decision if decision in ("BUY", "SELL") else directional_forecast
    )
    validated_win_rate = side_validation.get("validated_win_rate_pct")
    confidence_tier = "HIGHER_RELATIVE_CONFIDENCE" if directional_confidence >= 0.60 else "LOWER_RELATIVE_CONFIDENCE"
    from .intelligence import data_integrity_report, prediction_explanation
    data_health = data_integrity_report(candles, execution_m1=execution_m1)
    if not data_health.get("healthy", False):
        # Bad/stale/incomplete data remains a hard WAIT for safety.
        decision = "WAIT"
        side_validation = {}
        validated_win_rate = None
    elif qualified_decision == "WAIT":
        # Separate the requested directional forecast from trade qualification.
        # On healthy data, show the model's BUY/SELL direction instead of hiding
        # it behind the stricter profitability-validation gate.
        decision = directional_forecast
    wait_reasons = []
    if qualified_decision == "WAIT":
        if side_conflict == "BOTH_SIDES_PASS_CONFLICT":
            wait_reasons.append("BOTH_DIRECTIONS_PASS_CONFLICT")
        else:
            for side in ("BUY", "SELL"):
                detail = side_analysis[side]
                if not side_calibrations[side].get("enabled", False):
                    wait_reasons.append(f"{side}_CONFIDENCE_NOT_CALIBRATED")
                if detail["required_threshold_pct"] is None:
                    wait_reasons.append(f"{side}_NO_QUALIFIED_THRESHOLD")
                elif not detail["confidence_passes"]:
                    wait_reasons.append(f"{side}_CONFIDENCE_BELOW_THRESHOLD")
                if not detail["locked_test_validation_passes"]:
                    wait_reasons.append(f"{side}_LOCKED_TEST_NOT_VALIDATED")
    if not data_health.get("healthy", False):
        wait_reasons.append("MARKET_DATA_INTEGRITY_FAILED")
    explanation = prediction_explanation(p, calibrated_members, regime=regime, data_health=data_health)
    return {
        "wait_reasons": wait_reasons,
        "decision_gate_diagnostics": {
            "directional_forecast": directional_forecast,
            "qualified_decision": qualified_decision,
            "directional_forecast_is_unqualified": bool(qualified_decision == "WAIT" and data_health.get("healthy", False)),
            "calibrated_directional_confidence_pct": round(directional_confidence * 100, 2),
            "required_confidence_pct": round(float(spec["threshold"]) * 100, 2) if spec else None,
            "ensemble_consensus_pct": round(consensus_pct, 2),
            "locked_test_side_validated": bool(report.get("qualified_side_validation", {}).get(directional_forecast, {}).get("validated", False)),
            "buy_analysis": side_analysis["BUY"],
            "sell_analysis": side_analysis["SELL"],
            "side_conflict": side_conflict,
            "market_data_healthy": bool(data_health.get("healthy", False)),
        },
        "pair": pair, "signal": decision,
        "qualified_signal": qualified_decision if data_health.get("healthy", False) else "WAIT",
        "trade_qualification": "QUALIFIED" if qualified_decision in ("BUY", "SELL") and data_health.get("healthy", False) else "NOT_QUALIFIED",
        "flex_signal": flex_decision,
        "validated_win_rate_pct": validated_win_rate,
        "validation_sample_size": int(side_validation.get("signals", 0)),
        "recommended_signal": decision,
        "recommendation_policy": "DIRECTIONAL_FORECAST_WITH_SEPARATE_TRADE_QUALIFICATION",
        "flex_signal_status": "EXPERIMENTAL_ONLY_NOT_RECOMMENDED",
        "directional_forecast": directional_forecast,
        "directional_forecast_confidence_pct": side_analysis[directional_forecast]["calibrated_hit_rate_estimate_pct"],
        "confidence_tier": confidence_tier,
        "forecast_confidence": directional_confidence,
        "forecast_confidence_type": (
            "CALIBRATED_DIRECTIONAL_HIT_RATE_ESTIMATE"
            if confidence_calibration.get("enabled")
            else "UNCALIBRATED_RELATIVE_DIRECTIONAL_SCORE"
        ),
        "directional_probability_mass": directional_mass,
        "neutral_probability": float(p[1]),
        "directional_edge": float(abs(p[2] - p[0])),
        "ensemble_member_votes": ensemble_member_votes,
        "ensemble_member_probabilities": {name: cp.tolist() for name, cp in calibrated_members.items()},
        "specialist_votes": ensemble_member_votes,
        "consensus_votes": {"BUY": buy_votes, "SELL": sell_votes},
        "consensus_agreement_pct": consensus_pct,
        "forecast_status": "CONSENSUS_FORECAST" if consensus_pct >= 50.0 else "LOW_CONSENSUS_FORECAST",
        "p_sell": float(p[0]),
        "p_wait": float(p[1]), "p_buy": float(p[2]),
        "thresholds": report["thresholds"], "side_analysis": side_analysis,
        "feed_type": report["feed_type"],
        "market_regime": regime, "data_integrity": data_health,
        "prediction_explanation": explanation,
        "entry_lead_seconds": report["entry_lead_seconds"], "expiry_minutes": report["expiry_minutes"],
        "mode": "SHADOW / PAPER ONLY"
    }

from __future__ import annotations

import numpy as np

from .regime_ensemble import apply_regime_weights, fit_regime_weights


def select_regime_experts(
    oof_probabilities: dict[str, list[np.ndarray]],
    fold_labels: list[np.ndarray],
    fold_regimes: list[np.ndarray],
    global_weights: dict[str, float],
    *,
    min_regime_rows: int = 60,
    prior_strength: float = 250.0,
    temperature: float = 0.15,
    min_improvement: float = 0.002,
) -> dict:
    """Fit regime experts on earlier chronological OOF folds and test once on the last.

    The final fold is used only for a single retain/reject comparison. It is not
    used to estimate regime weights, regime cutoffs, or hyperparameters.
    """
    if not isinstance(oof_probabilities, dict) or not oof_probabilities:
        raise ValueError("OOF candidate probabilities are required")
    names = list(oof_probabilities)
    fold_count = len(fold_labels)
    if fold_count < 3 or len(fold_regimes) != fold_count:
        raise ValueError("At least three aligned chronological folds are required")
    if any(len(oof_probabilities[n]) != fold_count for n in names):
        raise ValueError("Every model must provide probabilities for every fold")

    train_probs = {name: np.concatenate(oof_probabilities[name][:-1], axis=0) for name in names}
    train_labels = np.concatenate([np.asarray(v) for v in fold_labels[:-1]])
    train_regimes = np.concatenate([np.asarray(v) for v in fold_regimes[:-1]])
    validation_labels = np.asarray(fold_labels[-1], dtype=int)
    validation_regimes = np.asarray(fold_regimes[-1])
    validation_probs = {
        name: np.asarray(oof_probabilities[name][-1], dtype=float) for name in names
    }
    if len(validation_labels) < 30:
        return {
            "mode": "global_fallback",
            "weights_by_regime": {"__GLOBAL__": dict(global_weights)},
            "global_validation_log_loss": None,
            "regime_validation_log_loss": None,
            "validation_rows": int(len(validation_labels)),
            "validation_is_final_oof_fold_only": True,
            "training_oof_folds": int(fold_count - 1),
            "minimum_validation_rows": 30,
            "retained_only_if_validation_improves": True,
            "reason": "insufficient_final_validation_rows",
        }
    if len(validation_regimes) != len(validation_labels):
        raise ValueError("Validation regimes and labels are misaligned")

    fitted = fit_regime_weights(
        train_probs, train_labels, train_regimes, global_weights,
        min_regime_rows=min_regime_rows,
        prior_strength=prior_strength,
        temperature=temperature,
    )
    adaptive = apply_regime_weights(validation_probs, validation_regimes, fitted)
    baseline = np.zeros_like(adaptive)
    normalized_global = np.asarray([global_weights[name] for name in names], dtype=float)
    if (not np.isfinite(normalized_global).all() or (normalized_global < 0).any()
            or normalized_global.sum() <= 0):
        raise ValueError("Global weights must have finite positive mass")
    normalized_global /= normalized_global.sum()
    for weight, name in zip(normalized_global, names):
        p = validation_probs[name]
        if p.shape != adaptive.shape or not np.isfinite(p).all() or (p < 0).any():
            raise ValueError("Validation probabilities must be finite aligned N x 3 matrices")
        row_sums = p.sum(axis=1)
        if (row_sums <= 0).any():
            raise ValueError("Validation probability rows must have positive mass")
        baseline += weight * p / row_sums[:, None]

    truth = validation_labels + 1
    rows = np.arange(len(truth))
    baseline_loss = float(-np.mean(np.log(np.clip(baseline[rows, truth], 1e-12, 1))))
    adaptive_loss = float(-np.mean(np.log(np.clip(adaptive[rows, truth], 1e-12, 1))))
    retained = bool(adaptive_loss + min_improvement < baseline_loss)
    return {
        "mode": "regime_adaptive" if retained else "global_fallback",
        "weights_by_regime": fitted if retained else {"__GLOBAL__": dict(global_weights)},
        "global_validation_log_loss": baseline_loss,
        "regime_validation_log_loss": adaptive_loss,
        "validation_rows": int(len(validation_labels)),
        "validation_is_final_oof_fold_only": True,
        "training_oof_folds": int(fold_count - 1),
        "minimum_required_log_loss_improvement": float(min_improvement),
        "retained_only_if_validation_improves": True,
    }

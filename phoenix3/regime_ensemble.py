from __future__ import annotations

import numpy as np


def _normalize_weights(weights: dict[str, float]) -> dict[str, float]:
    if not isinstance(weights, dict) or not weights:
        raise ValueError("Weights must be a non-empty model mapping")
    names = list(weights)
    values = np.asarray([weights[name] for name in names], dtype=float)
    if not np.isfinite(values).all() or (values < 0).any() or values.sum() <= 0:
        raise ValueError("Weights must be finite, non-negative and have positive mass")
    values /= values.sum()
    return {name: float(value) for name, value in zip(names, values)}


def fit_regime_weights(
    oof_probabilities: dict[str, np.ndarray],
    labels: np.ndarray,
    regimes: np.ndarray,
    global_weights: dict[str, float],
    *,
    min_regime_rows: int = 100,
    prior_strength: float = 250.0,
    temperature: float = 0.15,
) -> dict[str, dict[str, float]]:
    """Estimate shrinkage-stabilized expert weights from INNER out-of-fold data only.

    This is a research helper, not a live selector. Callers must supply predictions
    generated strictly out-of-fold inside the current training partition. Never pass
    locked-test or outer-validation outcomes here. Small regimes shrink toward the
    already-selected global ensemble rather than overfitting tiny samples.
    """
    if not isinstance(oof_probabilities, dict) or not oof_probabilities:
        raise ValueError("At least one model's OOF probabilities are required")
    names = list(oof_probabilities)
    base = _normalize_weights(global_weights)
    if set(base) != set(names):
        raise ValueError("Global weights and OOF model names must match")
    y_raw = np.asarray(labels)
    r = np.asarray(regimes)
    try:
        y_float = y_raw.astype(float)
    except (TypeError, ValueError) as exc:
        raise ValueError("Labels must be SELL=-1, WAIT=0, BUY=1") from exc
    if (y_float.ndim != 1 or r.ndim != 1 or len(y_float) != len(r)
            or not np.isfinite(y_float).all()
            or not np.equal(y_float, np.rint(y_float)).all()
            or not np.isin(y_float, (-1, 0, 1)).all()):
        raise ValueError("Labels and regimes must be aligned valid one-dimensional arrays")
    y = y_float.astype(int) + 1
    probs = {}
    for name, values in oof_probabilities.items():
        p = np.asarray(values, dtype=float)
        if p.shape != (len(y), 3) or not np.isfinite(p).all() or (p < 0).any():
            raise ValueError(f"Invalid OOF probability matrix for {name}")
        sums = p.sum(axis=1)
        if (sums <= 0).any():
            raise ValueError(f"OOF probabilities for {name} have zero-mass rows")
        probs[name] = np.clip(p / sums[:, None], 1e-12, 1.0)

    if min_regime_rows < 1 or not np.isfinite(prior_strength) or prior_strength < 0:
        raise ValueError("Regime minimum and prior strength are invalid")
    if not np.isfinite(temperature) or temperature <= 0:
        raise ValueError("Temperature must be finite and positive")

    output = {"__GLOBAL__": base}
    for regime in sorted(set(r.tolist()), key=lambda value: str(value)):
        mask = r == regime
        count = int(mask.sum())
        if count < min_regime_rows:
            output[str(regime)] = dict(base)
            continue
        losses = {}
        for name in names:
            p = probs[name][mask]
            losses[name] = float(-np.mean(np.log(p[np.arange(count), y[mask]])))
        best_loss = min(losses.values())
        # Softmax relative log-loss avoids unstable raw inverse-loss weights.
        scores = np.asarray([-(losses[name] - best_loss) / temperature for name in names])
        scores -= scores.max()
        expert = np.exp(scores)
        expert /= expert.sum()
        shrink = count / (count + float(prior_strength))
        mixed = {
            name: (1.0 - shrink) * base[name] + shrink * float(expert[i])
            for i, name in enumerate(names)
        }
        output[str(regime)] = _normalize_weights(mixed)
    return output


def apply_regime_weights(
    probabilities: dict[str, np.ndarray],
    regimes: np.ndarray,
    weights_by_regime: dict[str, dict[str, float]],
) -> np.ndarray:
    """Blend aligned model probabilities using previously fitted regime weights."""
    if not isinstance(probabilities, dict) or not probabilities:
        raise ValueError("Model probabilities are required")
    names = list(probabilities)
    arrays = {name: np.asarray(value, dtype=float) for name, value in probabilities.items()}
    first = arrays[names[0]]
    if first.ndim != 2 or first.shape[1] != 3:
        raise ValueError("Each model must provide an N x 3 probability matrix")
    n = len(first)
    r = np.asarray(regimes)
    if r.ndim != 1 or len(r) != n:
        raise ValueError("Regimes must align with prediction rows")
    for name, p in arrays.items():
        if p.shape != (n, 3) or not np.isfinite(p).all() or (p < 0).any():
            raise ValueError(f"Invalid prediction matrix for {name}")
        if (p.sum(axis=1) <= 0).any():
            raise ValueError(f"Prediction matrix for {name} has zero-mass rows")
    if "__GLOBAL__" not in weights_by_regime:
        raise ValueError("A global fallback weight mapping is required")
    out = np.zeros((n, 3), dtype=float)
    for i, regime in enumerate(r):
        mapping = weights_by_regime.get(str(regime), weights_by_regime["__GLOBAL__"])
        normalized = _normalize_weights(mapping)
        if set(normalized) != set(names):
            raise ValueError("Regime weights and model names must match")
        for name in names:
            out[i] += normalized[name] * arrays[name][i] / arrays[name][i].sum()
    out = np.clip(out, 1e-12, None)
    return out / out.sum(axis=1, keepdims=True)

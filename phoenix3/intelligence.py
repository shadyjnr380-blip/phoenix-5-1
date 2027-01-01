"""PHOENIX 3 research intelligence: safe adaptation, regime diagnostics and monitoring.

These helpers are deliberately side-effect free. They never mutate or promote the
active model. Any adaptive weights are research proposals computed from matured,
verified outcomes only; minimum samples and shrinkage reduce overreaction.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence
import numpy as np


DIRECTIONS = {-1: "SELL", 0: "WAIT", 1: "BUY"}


def _finite_vector(values, name):
    a = np.asarray(values, dtype=float).reshape(-1)
    if not np.isfinite(a).all():
        raise ValueError(f"{name} must contain only finite values")
    return a


def classify_regime(*, trend_efficiency: float, realized_volatility: float,
                    trend_low: float = 0.25, trend_high: float = 0.55,
                    volatility_low: float | None = None,
                    volatility_high: float | None = None) -> str:
    """Classify a row using cutoffs learned on development data, never test data."""
    values = [trend_efficiency, realized_volatility, trend_low, trend_high]
    if not np.isfinite(values).all() or realized_volatility < 0 or trend_low >= trend_high:
        raise ValueError("Invalid regime inputs or cutoffs")
    trend = "ranging" if trend_efficiency < trend_low else (
        "trending" if trend_efficiency >= trend_high else "mixed"
    )
    if volatility_low is None or volatility_high is None:
        vol = "normal"
    else:
        if not np.isfinite([volatility_low, volatility_high]).all() or volatility_low < 0 or volatility_low >= volatility_high:
            raise ValueError("Invalid volatility cutoffs")
        vol = "quiet" if realized_volatility < volatility_low else (
            "volatile" if realized_volatility >= volatility_high else "normal"
        )
    return f"{trend}_{vol}"


def calibration_report(probabilities, outcomes, bins=10):
    """Multiclass Brier/log-loss plus top-class reliability bins on matured labels."""
    p = np.asarray(probabilities, dtype=float)
    y = np.asarray(outcomes, dtype=int).reshape(-1)
    if p.ndim != 2 or p.shape != (len(y), 3) or len(y) == 0:
        raise ValueError("Expected N×3 probabilities and N outcomes")
    if not np.isfinite(p).all() or (p < 0).any() or not np.allclose(p.sum(1), 1, atol=1e-5):
        raise ValueError("Probabilities must be finite, non-negative and row-normalized")
    if not np.isin(y, [-1, 0, 1]).all():
        raise ValueError("Outcomes must be -1, 0 or 1")
    truth = np.column_stack([y == -1, y == 0, y == 1]).astype(float)
    eps = 1e-12
    confidence = p.max(axis=1)
    predicted = p.argmax(axis=1)
    correct = (predicted == y + 1).astype(float)
    edges = np.linspace(0, 1, bins + 1)
    rows = []
    ece = 0.0
    for lo, hi in zip(edges[:-1], edges[1:]):
        mask = (confidence >= lo) & ((confidence < hi) if hi < 1 else (confidence <= hi))
        if not mask.any():
            continue
        acc = float(correct[mask].mean())
        conf = float(confidence[mask].mean())
        ece += float(mask.mean()) * abs(acc - conf)
        rows.append({"lower": float(lo), "upper": float(hi), "count": int(mask.sum()),
                     "mean_confidence": conf, "accuracy": acc})
    decisive = y != 0
    directional_bins = []
    directional_ece = None
    directional_accuracy = None
    if decisive.any():
        dp = p[decisive][:, [0, 2]]
        directional_mass = dp.sum(axis=1)
        valid = directional_mass > eps
        dp = dp[valid]
        dy = y[decisive][valid]
        directional_confidence = dp.max(axis=1) / dp.sum(axis=1)
        directional_prediction = np.where(dp[:, 1] >= dp[:, 0], 1, -1)
        directional_correct = (directional_prediction == dy).astype(float)
        directional_ece = 0.0
        for lo, hi in zip(edges[:-1], edges[1:]):
            mask = (directional_confidence >= lo) & ((directional_confidence < hi) if hi < 1 else (directional_confidence <= hi))
            if not mask.any():
                continue
            acc = float(directional_correct[mask].mean())
            conf = float(directional_confidence[mask].mean())
            directional_ece += float(mask.mean()) * abs(acc - conf)
            directional_bins.append({"lower": float(lo), "upper": float(hi),
                "count": int(mask.sum()), "mean_confidence": conf, "accuracy": acc})
        directional_accuracy = float(directional_correct.mean())
    return {"rows": len(y), "brier_score": float(np.mean(np.sum((p-truth)**2, axis=1))),
            "log_loss": float(-np.mean(np.log(np.clip(p[np.arange(len(y)), y+1], eps, 1)))),
            "top_label_ece": float(ece), "reliability_bins": rows,
            "decisive_outcome_rows": int(decisive.sum()),
            "directional_accuracy_excluding_neutral": directional_accuracy,
            "directional_ece": float(directional_ece) if directional_ece is not None else None,
            "directional_reliability_bins": directional_bins,
            "mean_directional_probability_mass": float(np.mean(p[:, 0] + p[:, 2]))}


def data_integrity_report(candles, *, expected_seconds=900, max_gap_multiple=1.5, execution_m1=None, max_m1_age_seconds=180, now=None):
    """Return explicit feed-quality flags without silently repairing source candles."""
    import pandas as pd
    if not isinstance(candles, pd.DataFrame):
        raise TypeError("candles must be a pandas DataFrame")
    flags = []
    required = ["open", "high", "low", "close"]
    missing = [c for c in required if c not in candles.columns]
    if missing:
        flags.append({"code": "MISSING_OHLC_COLUMNS", "details": missing})
        return {"healthy": False, "rows": len(candles), "flags": flags}
    idx = candles.index
    if candles.empty:
        flags.append({"code": "M15_EMPTY_DATA"})
    if not isinstance(idx, pd.DatetimeIndex) or idx.tz is None:
        flags.append({"code": "TIMEZONE_MISSING"})
    else:
        if idx.has_duplicates:
            flags.append({"code": "DUPLICATE_TIMESTAMPS", "count": int(idx.duplicated().sum())})
        if not idx.is_monotonic_increasing:
            flags.append({"code": "TIMESTAMPS_NOT_SORTED"})
        if len(idx) and ((idx.minute % 15 != 0) | (idx.second != 0) | (idx.microsecond != 0)).any():
            flags.append({"code": "MISALIGNED_M15_TIMESTAMP"})
        if len(idx):
            current_time = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
            if current_time.tzinfo is None:
                raise ValueError("now must include a timezone")
            age_seconds = (current_time.tz_convert("UTC") - idx[-1].tz_convert("UTC")).total_seconds()
            if age_seconds > expected_seconds * 2:
                flags.append({"code": "STALE_LATEST_CANDLE", "age_seconds": float(age_seconds)})
            if age_seconds < -expected_seconds:
                flags.append({"code": "FUTURE_CANDLE_TIMESTAMP", "ahead_seconds": float(-age_seconds)})
        if len(idx) > 1:
            gaps = idx.to_series().diff().dt.total_seconds().dropna()
            if (gaps <= 0).any():
                flags.append({"code": "NON_POSITIVE_TIME_GAP"})
            # Only the newest three intervals matter for live actionability.
            # Older weekend/holiday closures must not make a fresh feed unhealthy.
            recent_gaps = gaps.tail(3)
            abnormal = recent_gaps[recent_gaps > expected_seconds * max_gap_multiple]
            if len(abnormal):
                flags.append({"code": "MISSING_OR_STALE_CANDLES", "count": int(len(abnormal)),
                              "largest_recent_gap_seconds": float(abnormal.max())})
    values = candles[required].apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float)
    if not np.isfinite(values).all():
        flags.append({"code": "NON_FINITE_OHLC", "count": int((~np.isfinite(values)).sum())})
    if np.isfinite(values).all():
        if (values <= 0).any():
            flags.append({"code": "NON_POSITIVE_PRICE"})
        o, h, l, c = values.T
        invalid = (h < np.maximum.reduce([o, l, c])) | (l > np.minimum.reduce([o, h, c]))
        if invalid.any():
            flags.append({"code": "IMPOSSIBLE_OHLC", "count": int(invalid.sum())})

    if execution_m1 is not None:
        if not isinstance(execution_m1, pd.DataFrame):
            raise TypeError("execution_m1 must be a pandas DataFrame")
        m1_required = ["open", "high", "low", "close"]
        missing_m1 = [c for c in m1_required if c not in execution_m1.columns]
        if missing_m1:
            flags.append({"code": "M1_MISSING_OHLC_COLUMNS", "details": missing_m1})
        elif execution_m1.empty:
            flags.append({"code": "M1_EMPTY_DATA"})
        else:
            m1_idx = execution_m1.index
            if not isinstance(m1_idx, pd.DatetimeIndex) or m1_idx.tz is None:
                flags.append({"code": "M1_TIMEZONE_MISSING"})
            else:
                if m1_idx.has_duplicates:
                    flags.append({"code": "M1_DUPLICATE_TIMESTAMPS",
                                  "count": int(m1_idx.duplicated().sum())})
                if not m1_idx.is_monotonic_increasing:
                    flags.append({"code": "M1_TIMESTAMPS_NOT_SORTED"})
                if len(m1_idx):
                    current_time = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
                    if current_time.tzinfo is None:
                        raise ValueError("now must include a timezone")
                    latest_m1_close = m1_idx[-1].tz_convert("UTC") + pd.Timedelta(minutes=1)
                    m1_age = (current_time.tz_convert("UTC") - latest_m1_close).total_seconds()
                    if m1_age > max_m1_age_seconds:
                        flags.append({"code": "M1_STALE_LATEST_CANDLE",
                                      "age_seconds": float(m1_age),
                                      "max_age_seconds": int(max_m1_age_seconds)})
                    if m1_age < -60:
                        flags.append({"code": "M1_FUTURE_CANDLE_TIMESTAMP",
                                      "ahead_seconds": float(-m1_age)})
                if len(m1_idx) > 1:
                    m1_gaps = m1_idx.to_series().diff().dt.total_seconds().dropna()
                    abnormal_m1 = m1_gaps.tail(5)
                    abnormal_m1 = abnormal_m1[abnormal_m1 > 180]
                    if len(abnormal_m1):
                        flags.append({"code": "M1_RECENT_MISSING_CANDLES",
                                      "count": int(len(abnormal_m1)),
                                      "largest_recent_gap_seconds": float(abnormal_m1.max())})
            m1_values = execution_m1[m1_required].apply(
                pd.to_numeric, errors="coerce"
            ).to_numpy(dtype=float)
            if not np.isfinite(m1_values).all():
                flags.append({"code": "M1_NON_FINITE_OHLC",
                              "count": int((~np.isfinite(m1_values)).sum())})
            if np.isfinite(m1_values).all():
                if (m1_values <= 0).any():
                    flags.append({"code": "M1_NON_POSITIVE_PRICE"})
                mo, mh, ml, mc = m1_values.T
                invalid_m1 = ((mh < np.maximum.reduce([mo, ml, mc]))
                              | (ml > np.minimum.reduce([mo, mh, mc])))
                if invalid_m1.any():
                    flags.append({"code": "M1_IMPOSSIBLE_OHLC",
                                  "count": int(invalid_m1.sum())})
    return {"healthy": not flags, "rows": int(len(candles)), "execution_m1_rows": int(len(execution_m1)) if execution_m1 is not None else None, "flags": flags}


def adaptive_member_weights(member_probabilities: Mapping[str, np.ndarray],
                            outcomes: Sequence[int], *, min_outcomes=100,
                            shrinkage=0.20) -> dict:
    """Propose weights from verified outcomes only; never auto-apply them.

    Scores use multiclass Brier loss. Shrinkage keeps proposals near equal
    weighting, while insufficient evidence returns equal weights unchanged.
    """
    if not member_probabilities:
        raise ValueError("At least one model member is required")
    y = np.asarray(outcomes, dtype=int).reshape(-1)
    if not np.isin(y, [-1, 0, 1]).all():
        raise ValueError("Outcomes must be -1, 0 or 1")
    names = sorted(member_probabilities)
    matrices = {}
    for name in names:
        p = np.asarray(member_probabilities[name], dtype=float)
        if p.shape != (len(y), 3) or not np.isfinite(p).all() or (p < 0).any() or not np.allclose(p.sum(1), 1, atol=1e-5):
            raise ValueError(f"Invalid probability matrix for {name}")
        matrices[name] = p
    equal = {name: 1 / len(names) for name in names}
    if len(y) < min_outcomes:
        return {"weights": equal, "sample_size": len(y), "adapted": False,
                "reason": "Insufficient matured verified outcomes"}
    truth = np.column_stack([y == -1, y == 0, y == 1]).astype(float)
    losses = {name: float(np.mean(np.sum((matrices[name]-truth)**2, axis=1))) for name in names}
    # Convert loss to bounded positive skill weights; shrink toward equal weights.
    raw = np.array([1 / max(losses[n], 1e-4) for n in names])
    raw /= raw.sum()
    blended = (1 - shrinkage) * raw + shrinkage / len(names)
    blended /= blended.sum()
    return {"weights": dict(zip(names, map(float, blended))), "sample_size": len(y),
            "adapted": True, "shrinkage": float(shrinkage), "brier_losses": losses,
            "reason": "Research proposal only; human review and locked-test validation required"}


def deterioration_report(outcomes: Sequence[int], *, baseline_rate: float,
                         min_recent=50, recent_window=100, alert_margin=0.05):
    """Detect a recent accuracy drop; ties are excluded from decisive outcomes."""
    y = np.asarray(outcomes, dtype=int).reshape(-1)
    if not np.isfinite([baseline_rate, alert_margin]).all() or not 0 <= baseline_rate <= 1 or alert_margin < 0:
        raise ValueError("Invalid baseline or alert margin")
    if not np.isin(y, [-1, 0, 1]).all():
        raise ValueError("Outcomes must be -1, 0 or 1")
    decisive = y[y != 0]
    recent = decisive[-recent_window:]
    if len(recent) < min_recent:
        return {"alert": False, "sample_size": int(len(recent)), "status": "INSUFFICIENT_EVIDENCE"}
    rate = float((recent == 1).mean())
    # One-sided approximate standard error; this is a monitoring alarm, not proof.
    se = float(np.sqrt(max(rate * (1-rate), 1e-9) / len(recent)))
    alert = rate < baseline_rate - alert_margin and rate + 1.96 * se < baseline_rate
    return {"alert": bool(alert), "sample_size": int(len(recent)),
            "recent_win_rate": rate, "baseline_win_rate": float(baseline_rate),
            "status": "PERFORMANCE_DETERIORATION" if alert else "NO_CONFIRMED_DETERIORATION"}


def prediction_explanation(probabilities, member_probabilities=None, *, regime="unknown",
                           data_health=None):
    """Human-readable evidence summary, not a causal feature attribution."""
    p = _finite_vector(probabilities, "probabilities")
    if p.shape != (3,) or (p < 0).any() or not np.isclose(p.sum(), 1, atol=1e-5):
        raise ValueError("Expected normalized SELL/WAIT/BUY probabilities")
    direction = "BUY" if p[2] >= p[0] else "SELL"
    directional_mass = float(p[0] + p[2])
    confidence = float((p[2] if direction == "BUY" else p[0]) / directional_mass) if directional_mass else 0.5
    explanation = [f"{direction} has the larger directional probability ({max(p[0],p[2]):.1%}).",
                   f"WAIT/neutral probability is {p[1]:.1%}.",
                   f"Relative directional confidence is {confidence:.1%}; it is not a measured win rate.",
                   f"Detected market regime: {regime}."]
    votes = {}
    if member_probabilities:
        for name, values in member_probabilities.items():
            q = _finite_vector(values, f"{name} probabilities")
            if q.shape != (3,) or not np.isclose(q.sum(), 1, atol=1e-5):
                raise ValueError(f"Invalid member probabilities for {name}")
            votes[name] = "BUY" if q[2] >= q[0] else "SELL"
        if votes:
            agreement = sum(v == direction for v in votes.values()) / len(votes)
            explanation.append(f"Model-member directional agreement: {agreement:.1%} ({len(votes)} members).")
    if data_health is not None:
        explanation.append("Market data checks: healthy." if data_health.get("healthy")
                           else "Market data checks: warning; treat this forecast as blocked pending review.")
    return {"direction": direction, "relative_confidence": confidence,
            "model_votes": votes, "explanation": explanation,
            "causal_attribution": False}


def challenger_decision(champion_metrics, challenger_metrics, *, minimum_signals=100):
    """Strict challenger gate; caller must still obtain human approval."""
    required = ("signals", "win_rate", "wilson_lower", "expectancy", "brier")
    for label, metrics in (("champion", champion_metrics), ("challenger", challenger_metrics)):
        if not isinstance(metrics, Mapping) or any(k not in metrics for k in required):
            return {"eligible": False, "reason": f"{label} evidence incomplete"}
        vals = [metrics[k] for k in required]
        if not np.isfinite(vals).all():
            return {"eligible": False, "reason": f"{label} evidence non-finite"}
    if challenger_metrics["signals"] < minimum_signals:
        return {"eligible": False, "reason": "Insufficient unseen decisive signals"}
    if challenger_metrics["win_rate"] < 0.60:
        return {"eligible": False, "reason": "Observed win rate below 60%"}
    if challenger_metrics["wilson_lower"] <= 0.50:
        return {"eligible": False, "reason": "Wilson lower bound does not clear 50%"}
    if challenger_metrics["expectancy"] <= champion_metrics["expectancy"]:
        return {"eligible": False, "reason": "Expectancy did not improve"}
    if challenger_metrics["brier"] >= champion_metrics["brier"]:
        return {"eligible": False, "reason": "Brier score did not improve"}
    return {"eligible": True, "reason": "Research gates passed; explicit human approval still required"}

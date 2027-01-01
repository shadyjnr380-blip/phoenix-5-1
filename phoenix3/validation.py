from __future__ import annotations
import math
import numpy as np
import pandas as pd


def purged_partitions(n: int, horizon: int, timestamps):
    """Chronological development split plus a completely held-out newest month.

    Development data is split 70/15/15 into train/calibration/selection.
    A full label horizon is purged at each boundary and immediately before
    the locked month. The newest calendar month is test-only.
    """
    if horizon < 1 or n < 1500:
        raise ValueError("Need at least 1,500 rows and a positive label horizon")
    idx = pd.DatetimeIndex(timestamps)
    if len(idx) != n or idx.tz is None or not idx.is_monotonic_increasing or idx.has_duplicates:
        raise ValueError("Timestamps must be unique, increasing, timezone-aware, and match row count")

    latest_year, latest_month = int(idx[-1].year), int(idx[-1].month)
    test_mask = (idx.year == latest_year) & (idx.month == latest_month)
    test = np.flatnonzero(test_mask)
    prelock = np.flatnonzero(~test_mask)
    if len(test) < 50 or len(prelock) <= horizon * 3:
        raise ValueError("Insufficient history for a newest-month lockbox")

    # Purge the final horizon of pre-lockbox observations so no development
    # label can settle inside the locked month.
    dev = prelock[:-horizon]
    a, b = int(len(dev) * .70), int(len(dev) * .85)
    parts = {
        "train": dev[:max(0, a - horizon)],
        "calibration": dev[a:max(a, b - horizon)],
        "selection": dev[b:],
        "test": test,
    }
    if min(len(parts[k]) for k in ("train", "calibration", "selection", "test")) < 50:
        raise ValueError("Insufficient rows after date-based purging")
    return parts


def wilson(wins: int, n: int, z: float = 1.959963984540054):
    if n <= 0:
        return [0.0, 0.0]
    p = wins / n
    d = 1 + z * z / n
    m = (p + z * z / (2 * n)) / d
    r = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / d
    return [max(0, m - r), min(1, m + r)]


def classification_report(y, pred, probs, payout: float):
    y = np.asarray(y, int)
    pred = np.asarray(pred, int)
    probs = np.asarray(probs, float)
    valid = pred != 0
    wins = int((pred[valid] == y[valid]).sum())
    n = int(valid.sum())
    accuracy = wins / n if n else None
    ev = float(np.mean(np.where(pred[valid] == y[valid], payout, -1.0))) if n else None
    return {
        "signals": n,
        "coverage_pct": 100 * n / len(y) if len(y) else 0.0,
        "accuracy_pct": 100 * accuracy if accuracy is not None else None,
        "accuracy_wilson_95_pct": [100 * x for x in wilson(wins, n)] if n else [None, None],
        "payout_adjusted_expectancy_per_stake": ev,
        "brier_score": float(np.mean((probs - np.eye(3)[y + 1]) ** 2)) if len(y) else None,
    }

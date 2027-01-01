"""Leakage audits and matched walk-forward macro ablation research for PHOENIX 3.

This module never changes active models. It accepts only already-normalized,
point-in-time release features and compares identical chronological folds.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

RELEASE_AUDIT_COLUMNS = {
    "currency", "indicator", "scheduled_at_utc", "released_at_utc",
    "consensus", "actual", "consensus_snapshot_at_utc", "actual_available_at_utc",
    "retrieved_at_utc", "decision_at_utc", "provider", "raw_record_hash",
}


def audit_point_in_time_releases(releases: pd.DataFrame) -> dict:
    """Validate the temporal provenance of each consensus/actual observation.

    A consensus snapshot must have been captured before the scheduled release
    and available by the decision time. Actuals are only eligible after both
    publication and retrieval. This audit does not silently repair timestamps.
    """
    if not isinstance(releases, pd.DataFrame):
        raise TypeError("releases must be a pandas DataFrame")
    missing = RELEASE_AUDIT_COLUMNS - set(releases.columns)
    if missing:
        raise ValueError(f"release audit missing columns: {sorted(missing)}")
    x = releases.copy()
    for col in ("scheduled_at_utc", "consensus_snapshot_at_utc",
                "retrieved_at_utc", "decision_at_utc"):
        x[col] = pd.to_datetime(x[col], utc=True, errors="coerce")
    if x[list(("scheduled_at_utc", "consensus_snapshot_at_utc",
               "retrieved_at_utc", "decision_at_utc"))].isna().any().any():
        raise ValueError("required PIT timestamps contain null or invalid values")
    x["released_at_utc"] = pd.to_datetime(
        x["released_at_utc"], utc=True, errors="coerce"
    )
    x["actual_available_at_utc"] = pd.to_datetime(
        x["actual_available_at_utc"], utc=True, errors="coerce"
    )
    actual_values = pd.to_numeric(x["actual"], errors="coerce")
    if (x["actual"].notna() & actual_values.isna()).any():
        raise ValueError("actual must be numeric when present")
    if x[["currency", "indicator", "provider", "raw_record_hash"]].isna().any().any():
        raise ValueError("release identity/provenance fields cannot be null")
    if x["raw_record_hash"].astype(str).str.len().eq(0).any():
        raise ValueError("raw_record_hash cannot be empty")
    consensus = pd.to_numeric(x["consensus"], errors="coerce")
    if consensus.isna().any():
        raise ValueError("consensus must be numeric for PIT consensus rows")
    before_release = x["consensus_snapshot_at_utc"] < x["scheduled_at_utc"]
    # retrieved_at_utc records when this archive was ingested by us. It may
    # be years after the historical decision and must not be used as the
    # market-availability timestamp. The provider snapshot timestamp is PIT.
    available = x["consensus_snapshot_at_utc"] <= x["decision_at_utc"]
    not_future = x["consensus_snapshot_at_utc"] <= x["decision_at_utc"]
    # Consensus and actual are separate point-in-time facts. A later actual
    # value in a historical provider row must not invalidate a valid pre-release
    # consensus snapshot; it is simply unavailable to that earlier decision.
    actual_visible = (
        x["actual"].isna() |
        (x["released_at_utc"].notna() & x["actual_available_at_utc"].notna() &
         (x["released_at_utc"] <= x["decision_at_utc"]) &
         (x["actual_available_at_utc"] >= x["released_at_utc"]) &
         (x["actual_available_at_utc"] <= x["decision_at_utc"]))
    )
    valid = before_release & available & not_future
    actual_valid = valid & actual_visible & x["actual"].notna()
    duplicate_hashes = int(x["raw_record_hash"].duplicated(keep=False).sum())
    return {
        "rows": int(len(x)),
        "pit_valid_rows": int(valid.sum()),
        "pit_invalid_rows": int((~valid).sum()),
        "pit_coverage_pct": float(100 * valid.mean()) if len(x) else 0.0,
        "actual_visible_rows": int(actual_valid.sum()),
        "actual_unavailable_rows": int((valid & ~actual_visible).sum()),
        "duplicate_hash_rows": duplicate_hashes,
        "valid_mask": valid.to_numpy(dtype=bool).tolist(),
        "actual_valid_mask": actual_valid.to_numpy(dtype=bool).tolist(),
        "rules": {
            "consensus_snapshot_before_scheduled_release": True,
            "provider_snapshot_available_no_later_than_decision": True,
            "archive_retrieval_timestamp_is_provenance_only": True,
            "actual_visible_only_after_release_and_historical_first_seen": True,
            "retrieved_at_is_ingestion_provenance_not_historical_availability": True,
        },
    }


def _metrics(y_true, probabilities):
    classes = np.array([-1, 0, 1])
    p = np.asarray(probabilities, dtype=float)
    pred = classes[np.argmax(p, axis=1)]
    decided = pred != 0
    wins = int((pred[decided] == y_true[decided]).sum())
    n = int(decided.sum())
    return {
        "rows": int(len(y_true)),
        "directional_signals": n,
        "directional_coverage_pct": float(100 * n / len(y_true)) if len(y_true) else 0.0,
        "forced_direction_accuracy_pct": float(
            100 * (pred[decided] == y_true[decided]).mean()
        ) if n else 0.0,
        "multiclass_log_loss": float(log_loss(
            y_true, p, labels=classes
        )),
        "multiclass_brier_score": float(np.mean(
            np.sum((p - np.eye(3)[np.searchsorted(classes, y_true)]) ** 2, axis=1)
        )),
    }


def compare_macro_ablation(technical: pd.DataFrame, macro: pd.DataFrame,
                           labels: pd.Series, *, folds: int = 3,
                           min_train_rows: int = 500) -> dict:
    """Compare technical-only, macro-only and combined on identical forward folds.

    Each fold trains on all earlier rows and tests only on the next contiguous
    block. No hyperparameter tuning or test-driven feature selection occurs.
    Class order is SELL(-1), WAIT(0), BUY(1). This is research diagnostics,
    not a promotion gate.
    """
    if folds < 2 or min_train_rows < 100:
        raise ValueError("need at least two folds and 100 training rows")
    if not all(isinstance(v, (pd.DataFrame, pd.Series))
               for v in (technical, macro, labels)):
        raise TypeError("technical/macro must be DataFrames and labels a Series")
    if not technical.index.equals(macro.index) or not technical.index.equals(labels.index):
        raise ValueError("technical, macro and labels must have identical aligned indexes")
    idx = technical.index
    if (not isinstance(idx, pd.DatetimeIndex) or idx.tz is None or
            idx.has_duplicates or not idx.is_monotonic_increasing):
        raise ValueError("input index must be unique, increasing, timezone-aware")
    y = pd.to_numeric(labels, errors="coerce")
    if y.isna().any() or not set(y.astype(int).unique()).issubset({-1, 0, 1}):
        raise ValueError("labels must contain only -1, 0, 1")
    blocks = [b for b in np.array_split(np.arange(len(idx)), folds + 1) if len(b)]
    if len(blocks) != folds + 1 or len(blocks[0]) < min_train_rows:
        raise ValueError("insufficient rows for requested expanding-window folds")
    groups = {
        "technical_only": technical,
        "macro_only": macro,
        "technical_plus_macro": pd.concat([technical, macro], axis=1),
    }
    results = {}
    yy = y.to_numpy(dtype=int)
    for name, frame in groups.items():
        if frame.columns.duplicated().any():
            raise ValueError(f"{name} has duplicate feature names")
        x = frame.apply(pd.to_numeric, errors="coerce").replace(
            [np.inf, -np.inf], np.nan
        )
        if x.isna().all(axis=0).any():
            raise ValueError(f"{name} contains an entirely missing feature")
        fold_reports = []
        for k in range(1, len(blocks)):
            test_idx = blocks[k]
            # PHOENIX labels settle 16 minutes after the signal close. Purge
            # two M15 observations at the train/test boundary to prevent
            # overlapping label horizons from leaking across folds.
            train_idx = np.concatenate(blocks[:k])
            train_idx = train_idx[train_idx < int(test_idx[0]) - 2]
            if len(train_idx) < min_train_rows:
                raise ValueError("fold has too few training rows after two-bar label purge")
            model = make_pipeline(
                SimpleImputer(strategy="median", add_indicator=True),
                StandardScaler(),
                LogisticRegression(
                    max_iter=1500, class_weight="balanced",
                    random_state=41
                ),
            )
            model.fit(x.iloc[train_idx], yy[train_idx])
            raw = model.predict_proba(x.iloc[test_idx])
            aligned = np.full((len(test_idx), 3), 1e-8, dtype=float)
            for col, cls in enumerate(model[-1].classes_):
                aligned[:, int(cls) + 1] = raw[:, col]
            aligned /= aligned.sum(axis=1, keepdims=True)
            fold_reports.append({
                "fold": k,
                "train_rows": int(len(train_idx)),
                "train_end": str(idx[train_idx[-1]]),
                "test_start": str(idx[test_idx[0]]),
                "test_end": str(idx[test_idx[-1]]),
                **_metrics(yy[test_idx], aligned),
            })
        results[name] = {
            "folds": fold_reports,
            "mean_log_loss": float(np.mean([r["multiclass_log_loss"] for r in fold_reports])),
            "mean_brier_score": float(np.mean([r["multiclass_brier_score"] for r in fold_reports])),
            "mean_directional_accuracy_pct": float(np.mean([
                r["forced_direction_accuracy_pct"] for r in fold_reports
            ])),
            "mean_directional_coverage_pct": float(np.mean([
                r["directional_coverage_pct"] for r in fold_reports
            ])),
        }
    return {
        "method": "expanding_window_matched_folds_logistic_baseline",
        "fold_count": folds,
        "min_train_rows": min_train_rows,
        "purge_bars": 2,
        "locked_test": False,
        "model_promotion_allowed": False,
        "comparisons": results,
        "interpretation": (
            "Compare macro-only and combined against technical-only on the same "
            "forward folds. A lower log loss/Brier is better; directional accuracy "
            "must be interpreted with coverage and sample size."
        ),
    }

"""OTC-only candidate training and locked holdout validation.

The adapter refuses generic FX data. It consumes only candles returned by the
Pocket Option runtime's verified OTC export and never overwrites the active model.
"""
from __future__ import annotations

import json
import math
import threading
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .features import FEATURES, make_features, make_labels
from .model import LogisticModel

_lock = threading.RLock()
_stop = threading.Event()
_worker: threading.Thread | None = None
_status: dict[str, Any] = {"status": "IDLE", "candidate": "None", "detail": "No OTC candidate training run."}
ROOT = Path(__file__).resolve().parents[1]
CANDIDATE_DIR = ROOT / "models" / "candidates"


def _wilson_lower(wins: int, n: int, z: float = 1.96) -> float:
    if n <= 0:
        return 0.0
    p = wins / n
    den = 1 + z*z/n
    centre = p + z*z/(2*n)
    margin = z * math.sqrt((p*(1-p) + z*z/(4*n))/n)
    return (centre-margin)/den


def _verified_frames() -> dict[str, pd.DataFrame]:
    try:
        from .pocket_option_runtime import load_verified_otc_candles
    except ImportError as exc:
        raise RuntimeError("Pocket Option verified OTC candle exporter is not installed.") from exc
    payload = load_verified_otc_candles()
    if not isinstance(payload, dict) or payload.get("symbol") != "EURUSD_otc":
        raise RuntimeError("Training requires the exact EURUSD_otc feed symbol.")
    if payload.get("source") != "Pocket Option EUR/USD OTC" or payload.get("verified") is not True:
        raise RuntimeError("Candle provenance is not verified as Pocket Option OTC.")
    frames = payload.get("timeframes")
    if not isinstance(frames, dict) or set(("M15", "H1", "H4")) - set(frames):
        raise RuntimeError("Verified OTC M15, H1 and H4 candle frames are required.")
    result = {}
    for tf in ("M15", "H1", "H4"):
        df = frames[tf].copy()
        required = {"open", "high", "low", "close"}
        if not required.issubset(df.columns):
            raise RuntimeError(f"{tf} candles are missing OHLC fields.")
        if not isinstance(df.index, pd.DatetimeIndex):
            if "timestamp" not in df.columns:
                raise RuntimeError(f"{tf} candles require timestamps.")
            df = df.set_index(pd.to_datetime(df.pop("timestamp"), utc=True))
        df = df.sort_index()
        if df.index.has_duplicates or not df.index.is_monotonic_increasing:
            raise RuntimeError(f"{tf} candle timestamps are not unique and ordered.")
        if len(df) < 1000 or not np.isfinite(df[["open","high","low","close"]].to_numpy()).all():
            raise RuntimeError(f"{tf} OTC history is insufficient or contains invalid prices.")
        result[tf] = df
    return result


def _train_candidate() -> dict[str, Any]:
    frames = _verified_frames()
    features = make_features(frames)
    labels = make_labels(features, horizon=32, reward_atr=3.0, risk_atr=1.5)
    x = features[FEATURES].replace([np.inf, -np.inf], np.nan)
    valid = labels.notna() & x.notna().all(axis=1)
    x, y = x.loc[valid], labels.loc[valid]
    n = len(x)
    a, b = int(n*.70), int(n*.85)
    # Purge 33 bars around chronological boundaries to prevent label leakage.
    train_x, train_y = x.iloc[:max(0,a-33)], y.iloc[:max(0,a-33)]
    val_x, val_y = x.iloc[a+33:max(a+33,b-33)], y.iloc[a+33:max(a+33,b-33)]
    test_x, test_y = x.iloc[b+33:], y.iloc[b+33:]
    if len(train_x) < 500 or len(val_x) < 50 or len(test_x) < 50:
        raise RuntimeError("Not enough independent OTC-labelled history for train/validation/test.")
    if train_y.nunique() < 2 or val_y.nunique() < 2 or test_y.nunique() < 2:
        raise RuntimeError("OTC dataset does not contain both directional outcome classes in every split.")
    model = LogisticModel().fit(train_x.to_numpy(), train_y.to_numpy())
    vp = model.predict_proba(val_x.to_numpy())
    tp = model.predict_proba(test_x.to_numpy())
    # Freeze threshold on validation; report untouched test outcomes separately.
    val_mask = (vp >= .60) | (vp <= .40)
    test_mask = (tp >= .60) | (tp <= .40)
    val_pred = (vp[val_mask] >= .60).astype(int)
    test_pred = (tp[test_mask] >= .60).astype(int)
    val_actual = val_y.to_numpy()[val_mask]
    test_actual = test_y.to_numpy()[test_mask]
    val_wins = int((val_pred == val_actual).sum())
    test_wins = int((test_pred == test_actual).sum())
    val_rate = val_wins/len(val_actual) if len(val_actual) else 0.0
    test_rate = test_wins/len(test_actual) if len(test_actual) else 0.0
    # Conservative 1.5R reward / 1R risk expectancy proxy.
    expectancy = test_rate*1.5 - (1-test_rate)
    gate = (
        len(val_actual) >= 30 and len(test_actual) >= 30
        and val_rate >= .60 and test_rate >= .60
        and _wilson_lower(len(test_actual) and test_wins or 0, len(test_actual)) > .50
        and expectancy > 0
    )
    CANDIDATE_DIR.mkdir(parents=True, exist_ok=True)
    model_path = CANDIDATE_DIR / "EURUSD_otc_candidate.json"
    model.save(model_path)
    report = {
        "symbol": "EURUSD_otc", "source": "Pocket Option EUR/USD OTC",
        "train_rows": len(train_x), "validation_rows": len(val_x), "locked_test_rows": len(test_x),
        "validation_signals": len(val_actual), "validation_win_rate": val_rate,
        "locked_test_signals": len(test_actual), "locked_test_win_rate": test_rate,
        "locked_test_wilson_lower_95": _wilson_lower(test_wins, len(test_actual)),
        "locked_test_expectancy_R": expectancy,
        "candidate_passed": bool(gate), "candidate_model": str(model_path),
        "active_model_replaced": False,
    }
    (CANDIDATE_DIR / "EURUSD_otc_report.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    return report


def _run() -> None:
    global _status
    try:
        if _stop.is_set():
            return
        with _lock:
            _status = {"status": "RUNNING", "candidate": "Training", "detail": "Building OTC-only candidate on verified Pocket Option candles."}
        report = _train_candidate()
        with _lock:
            _status = {"status": "COMPLETED", "candidate": "PASSED" if report["candidate_passed"] else "FAILED VALIDATION", "detail": json.dumps(report, separators=(",", ":"))}
    except Exception as exc:
        with _lock:
            _status = {"status": "FAILED", "candidate": "Not promoted", "detail": str(exc)}
    finally:
        _stop.clear()


def start_training_job() -> str:
    global _worker
    with _lock:
        if _worker and _worker.is_alive():
            return "Already running"
        _stop.clear()
        _worker = threading.Thread(target=_run, name="phoenix-otc-training", daemon=True)
        _worker.start()
    return "OTC candidate training started"


def stop_training_job() -> str:
    _stop.set()
    return "Stop requested; current fit will finish before the worker exits."


def training_status() -> dict[str, Any]:
    with _lock:
        return dict(_status)


def analyze_daily_results(predictions: list[dict[str, Any]]) -> dict[str, Any]:
    resolved = [p for p in predictions if p.get("outcome") in ("PASS", "FAIL")]
    wins = sum(p["outcome"] == "PASS" for p in resolved)
    losses = len(resolved)-wins
    by_direction = {}
    for direction in ("BUY", "SELL"):
        subset = [p for p in resolved if p.get("direction") == direction]
        by_direction[direction] = {
            "count": len(subset),
            "passes": sum(p["outcome"] == "PASS" for p in subset),
            "failures": sum(p["outcome"] == "FAIL" for p in subset),
        }
    return {
        "resolved": len(resolved), "pending": len(predictions)-len(resolved),
        "passes": wins, "failures": losses,
        "pass_rate": wins/len(resolved) if resolved else None,
        "by_direction": by_direction,
        "learning_note": "This is an evidence report only. No model weights or live strategy were changed.",
        "candidate_status": training_status().get("candidate"),
    }

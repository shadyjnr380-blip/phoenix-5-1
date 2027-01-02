"""Persistent, feed-isolated public FX history archive for OneBrain research.

Dukascopy BID candles are general interbank-market reference data. They are
never relabelled as Pocket Option OTC, never used to settle OTC forecasts, and
never authorize a live signal. This worker downloads bounded monthly chunks,
resumes from durable cursors, and writes descriptive pattern research only.
"""
from __future__ import annotations

import importlib
import json
import logging
import os
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import joblib
import numpy as np
from sklearn.impute import SimpleImputer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, balanced_accuracy_score, f1_score, log_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

log = logging.getLogger("phoenix3.external_history_archive")

DB_PATH = Path(os.environ.get("PHOENIX_EXTERNAL_HISTORY_DB", "/data/phoenix3_external_fx_history.sqlite3"))
REPORT_PATH = Path(os.environ.get("PHOENIX_EXTERNAL_HISTORY_REPORT", "/data/phoenix3_external_fx_archive_report.json"))
MODEL_DIR = Path(os.environ.get("PHOENIX_EXTERNAL_HISTORY_MODEL_DIR", "/data/phoenix3_external_fx_models"))
START_DATE = date.fromisoformat(os.environ.get("PHOENIX_EXTERNAL_HISTORY_START", "2020-01-01"))
REQUEST_PAUSE_SECONDS = max(5, int(os.environ.get("PHOENIX_EXTERNAL_HISTORY_REQUEST_PAUSE", "15")))
RETRY_SECONDS = max(60, int(os.environ.get("PHOENIX_EXTERNAL_HISTORY_RETRY_SECONDS", "300")))
RESEARCH_INTERVAL_SECONDS = max(3600, int(os.environ.get("PHOENIX_EXTERNAL_HISTORY_RESEARCH_INTERVAL_SECONDS", "21600")))
CHUNK_DAYS_MAX = 31

# Start with major liquid FX pairs plus selected crosses. Expand only when the
# installed provider exposes the exact instrument identifier.
INSTRUMENTS = {
    "EURUSD": "I_EUR_USD",
    "GBPUSD": "I_GBP_USD",
    "USDJPY": "I_USD_JPY",
    "AUDUSD": "I_AUD_USD",
    "USDCAD": "I_USD_CAD",
    "USDCHF": "I_USD_CHF",
    "NZDUSD": "I_NZD_USD",
    "EURJPY": "I_EUR_JPY",
    "GBPJPY": "I_GBP_JPY",
    "EURGBP": "I_EUR_GBP",
}
FEED_ID = "DUKASCOPY_FX_BID_M15_ARCHIVE_V1"
_PRICE_BASIS = "BID"
_lock = threading.RLock()
_stop = threading.Event()
_thread: threading.Thread | None = None
_runtime: dict[str, Any] = {
    "status": "STOPPED",
    "detail": "External historical research worker has not started.",
    "provider": "Dukascopy",
    "feed_id": FEED_ID,
    "price_basis": _PRICE_BASIS,
    "timeframe": "M15",
    "symbols": list(INSTRUMENTS),
    "last_download_at": None,
    "last_review_at": None,
    "total_bars": 0,
}


def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=30000")
    return db


def _init_db():
    with _connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS external_fx_candles (
            feed_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            symbol TEXT NOT NULL,
            price_basis TEXT NOT NULL,
            timeframe_minutes INTEGER NOT NULL,
            timestamp TEXT NOT NULL,
            open REAL NOT NULL,
            high REAL NOT NULL,
            low REAL NOT NULL,
            close REAL NOT NULL,
            volume REAL,
            ingested_at TEXT NOT NULL,
            PRIMARY KEY(feed_id,symbol,price_basis,timeframe_minutes,timestamp)
        );
        CREATE INDEX IF NOT EXISTS idx_external_fx_time
            ON external_fx_candles(feed_id,symbol,timestamp);
        CREATE TABLE IF NOT EXISTS external_fx_archive_state (
            symbol TEXT PRIMARY KEY,
            next_start TEXT NOT NULL,
            last_success_at TEXT,
            last_error TEXT,
            rows_total INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS external_fx_research (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            feed_id TEXT NOT NULL,
            symbol TEXT NOT NULL,
            report_json TEXT NOT NULL,
            UNIQUE(feed_id,symbol,created_at)
        );
        """)
        now = datetime.now(timezone.utc).isoformat()
        for symbol in INSTRUMENTS:
            db.execute(
                """INSERT OR IGNORE INTO external_fx_archive_state
                (symbol,next_start,updated_at) VALUES(?,?,?)""",
                (symbol, START_DATE.isoformat(), now),
            )


def _month_after(value: date) -> date:
    return date(value.year + (value.month == 12), 1 if value.month == 12 else value.month + 1, 1)


def _month_end(value: date) -> date:
    return _month_after(value) - timedelta(days=1)


def _load_provider(symbol: str):
    try:
        module = importlib.import_module("dukascopy_python")
        instruments = importlib.import_module("dukascopy_python.instruments")
        instrument = getattr(instruments, INSTRUMENTS[symbol])
        return module, instrument
    except (ImportError, AttributeError, KeyError) as exc:
        raise RuntimeError(
            f"Dukascopy provider or instrument mapping unavailable for {symbol}"
        ) from exc


def _fetch_month(symbol: str, start: date, end: date) -> pd.DataFrame:
    duka, instrument = _load_provider(symbol)
    candles = duka.fetch_candles(
        instrument=instrument,
        interval=15,
        time_unit=duka.TimeUnit.MINUTE,
        offer_side=duka.OfferSide.BID,
        start=datetime(start.year, start.month, start.day, tzinfo=timezone.utc),
        end=datetime(end.year, end.month, end.day, tzinfo=timezone.utc),
        version=1,
    )
    records = []
    for candle in candles:
        timestamp = pd.to_datetime(getattr(candle, "timestamp"), utc=True, errors="coerce")
        try:
            row = {
                "timestamp": timestamp,
                "open": float(getattr(candle, "open")),
                "high": float(getattr(candle, "high")),
                "low": float(getattr(candle, "low")),
                "close": float(getattr(candle, "close")),
                "volume": float(getattr(candle, "volume", 0) or 0),
            }
        except (TypeError, ValueError, AttributeError):
            continue
        values = [row[k] for k in ("open", "high", "low", "close")]
        if (pd.isna(timestamp) or timestamp < pd.Timestamp(start, tz="UTC")
                or timestamp >= pd.Timestamp(end, tz="UTC")
                or timestamp.minute % 15 or timestamp.second or timestamp.microsecond):
            continue
        if not all(pd.notna(v) and v > 0 for v in values):
            continue
        if row["high"] < max(row["open"], row["low"], row["close"]):
            continue
        if row["low"] > min(row["open"], row["high"], row["close"]):
            continue
        if not pd.notna(row["volume"]) or row["volume"] < 0:
            row["volume"] = 0.0
        records.append(row)
    if not records:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"],
                            index=pd.DatetimeIndex([], tz="UTC", name="timestamp"))
    frame = pd.DataFrame(records).set_index("timestamp").sort_index()
    frame = frame[~frame.index.duplicated(keep="last")]
    return frame


def _store_month(symbol: str, frame: pd.DataFrame, next_start: date) -> int:
    now = datetime.now(timezone.utc).isoformat()
    inserted = 0
    with _connect() as db:
        for timestamp, row in frame.iterrows():
            cur = db.execute(
                """INSERT OR IGNORE INTO external_fx_candles
                (feed_id,provider,symbol,price_basis,timeframe_minutes,timestamp,
                 open,high,low,close,volume,ingested_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (FEED_ID, "Dukascopy", symbol, _PRICE_BASIS, 15,
                 timestamp.isoformat(), float(row.open), float(row.high),
                 float(row.low), float(row.close),
                 float(row.volume) if pd.notna(row.volume) else None, now),
            )
            inserted += cur.rowcount
        total = db.execute(
            "SELECT COUNT(*) FROM external_fx_candles WHERE feed_id=? AND symbol=?",
            (FEED_ID, symbol),
        ).fetchone()[0]
        db.execute(
            """UPDATE external_fx_archive_state
            SET next_start=?,last_success_at=?,last_error=NULL,rows_total=?,updated_at=?
            WHERE symbol=?""",
            (next_start.isoformat(), now, int(total), now, symbol),
        )
    return inserted


def _record_error(symbol: str, exc: Exception):
    now = datetime.now(timezone.utc).isoformat()
    with _connect() as db:
        db.execute(
            "UPDATE external_fx_archive_state SET last_error=?,updated_at=? WHERE symbol=?",
            (f"{type(exc).__name__}: {str(exc)[:300]}", now, symbol),
        )


def _train_historical_research_model(symbol: str, frame: pd.DataFrame) -> dict[str, Any]:
    """Fit an isolated next-M15-bar research model; never an OTC/live signal model."""
    if len(frame) < 600:
        return {"status": "COLLECTING_HISTORY", "bars_available": int(len(frame)),
                "minimum_bars": 600, "model_used_for_signals": False}
    close = pd.to_numeric(frame["close"], errors="coerce")
    open_ = pd.to_numeric(frame["open"], errors="coerce")
    high = pd.to_numeric(frame["high"], errors="coerce")
    low = pd.to_numeric(frame["low"], errors="coerce")
    log_return = np.log(close / close.shift(1))
    candle_range = (high - low).replace(0, np.nan)
    features = pd.DataFrame(index=frame.index)
    for lag in (1, 2, 4, 8, 16):
        features[f"log_return_lag_{lag}"] = log_return.shift(lag - 1)
    for window in (8, 20, 32, 96):
        features[f"volatility_{window}"] = log_return.rolling(window, min_periods=window).std()
    features["momentum_4"] = np.log(close / close.shift(4))
    features["momentum_16"] = np.log(close / close.shift(16))
    features["momentum_32"] = np.log(close / close.shift(32))
    for window in (8, 32, 96):
        features[f"trend_distance_{window}"] = close / close.rolling(window, min_periods=window).mean() - 1.0
    gains = log_return.clip(lower=0)
    losses = -log_return.clip(upper=0)
    for window in (7, 14):
        avg_gain = gains.rolling(window, min_periods=window).mean()
        avg_loss = losses.rolling(window, min_periods=window).mean().replace(0, np.nan)
        relative_strength = avg_gain / avg_loss
        features[f"rsi_{window}"] = 100.0 - (100.0 / (1.0 + relative_strength))
    features["range_to_price"] = candle_range / close
    features["body_to_range"] = (close - open_).abs() / candle_range
    features["hour_sin"] = np.sin(2.0 * np.pi * frame.index.hour / 24.0)
    features["hour_cos"] = np.cos(2.0 * np.pi * frame.index.hour / 24.0)
    features["weekday_sin"] = np.sin(2.0 * np.pi * frame.index.dayofweek / 7.0)
    features["weekday_cos"] = np.cos(2.0 * np.pi * frame.index.dayofweek / 7.0)
    features["signed_body_to_range"] = (close - open_) / candle_range
    features["upper_wick_to_range"] = (high - frame[["open", "close"]].max(axis=1)) / candle_range
    features["lower_wick_to_range"] = (frame[["open", "close"]].min(axis=1) - low) / candle_range
    features["close_location"] = (close - low) / candle_range
    features["trend_distance_32"] = close / close.rolling(32, min_periods=32).mean() - 1.0
    features["directional_efficiency_16"] = (
        (close - close.shift(16)).abs()
        / close.diff().abs().rolling(16, min_periods=16).sum().replace(0, np.nan)
    )
    future_return = np.log(close.shift(-1) / close)
    neutral_band = log_return.rolling(32, min_periods=32).std() * 0.10
    labels = pd.Series(
        np.select([future_return > neutral_band, future_return < -neutral_band], [1, -1], default=0),
        index=frame.index,
        dtype="int64",
    )
    valid = features.replace([np.inf, -np.inf], np.nan).notna().all(axis=1) & future_return.notna() & neutral_band.notna()
    x = features.loc[valid]
    y = labels.loc[valid]
    if len(x) < 500 or y.nunique() < 2:
        return {"status": "INSUFFICIENT_CLASS_HISTORY", "usable_rows": int(len(x)),
                "classes_present": sorted(int(v) for v in y.unique()),
                "model_used_for_signals": False}
    n = len(x)
    train_end = int(n * 0.70)
    validation_end = int(n * 0.85)
    # Purge one bar at each boundary because labels look one M15 bar ahead.
    train_x, train_y = x.iloc[:max(0, train_end - 1)], y.iloc[:max(0, train_end - 1)]
    validation_x, validation_y = x.iloc[train_end + 1:max(train_end + 1, validation_end - 1)], y.iloc[train_end + 1:max(train_end + 1, validation_end - 1)]
    test_x, test_y = x.iloc[validation_end + 1:], y.iloc[validation_end + 1:]
    if len(train_x) < 300 or len(validation_x) < 50 or len(test_x) < 50 or train_y.nunique() < 2:
        return {"status": "INSUFFICIENT_CHRONOLOGICAL_SPLIT", "usable_rows": int(n),
                "train_rows": int(len(train_x)), "validation_rows": int(len(validation_x)),
                "test_rows": int(len(test_x)), "model_used_for_signals": False}
    classes = np.array([-1, 0, 1], dtype=int)

    def wilson_interval_pct(successes: int, total: int) -> list[float] | None:
        """95% Wilson interval for ordinary accuracy; not a balanced-accuracy CI."""
        if total <= 0:
            return None
        z = 1.959963984540054
        p = successes / total
        denominator = 1.0 + (z * z / total)
        centre = (p + z * z / (2.0 * total)) / denominator
        margin = (z * np.sqrt((p * (1.0 - p) / total) + (z * z / (4.0 * total * total)))) / denominator
        return [round(100.0 * max(0.0, centre - margin), 2),
                round(100.0 * min(1.0, centre + margin), 2)]

    def evaluate(model, part_x, part_y):
        raw = model.predict_proba(part_x)
        probabilities = np.full((len(part_x), 3), 1e-8, dtype=float)
        for column, class_value in enumerate(model[-1].classes_):
            probabilities[:, int(class_value) + 1] = raw[:, column]
        probabilities /= probabilities.sum(axis=1, keepdims=True)
        predicted = classes[np.argmax(probabilities, axis=1)]
        one_hot = np.eye(3)[np.searchsorted(classes, part_y.to_numpy(dtype=int))]
        correct = int(np.sum(predicted == part_y.to_numpy(dtype=int)))
        return {
            "rows": int(len(part_y)),
            "accuracy_pct": float(100.0 * accuracy_score(part_y, predicted)),
            "accuracy_95pct_wilson_interval_pct": wilson_interval_pct(correct, len(part_y)),
            "balanced_accuracy_pct": float(100.0 * balanced_accuracy_score(part_y, predicted)),
            "macro_f1_pct": float(100.0 * f1_score(part_y, predicted, labels=classes, average="macro", zero_division=0)),
            "log_loss": float(log_loss(part_y, probabilities, labels=classes)),
            "brier_score": float(np.mean(np.sum((probabilities - one_hot) ** 2, axis=1))),
            "directional_coverage_pct": float(100.0 * np.mean(predicted != 0)),
        }

    def evaluate_predictions(part_y, predicted):
        """Score a simple benchmark on exactly the same locked rows as the model."""
        predicted = np.asarray(predicted, dtype=int)
        actual = part_y.to_numpy(dtype=int)
        correct = int(np.sum(predicted == actual))
        return {
            "rows": int(len(actual)),
            "accuracy_pct": float(100.0 * accuracy_score(actual, predicted)),
            "accuracy_95pct_wilson_interval_pct": wilson_interval_pct(correct, len(actual)),
            "balanced_accuracy_pct": float(100.0 * balanced_accuracy_score(actual, predicted)),
            "macro_f1_pct": float(100.0 * f1_score(actual, predicted, labels=classes, average="macro", zero_division=0)),
            "directional_coverage_pct": float(100.0 * np.mean(predicted != 0)),
        }

    candidates = {
        "logistic_regression": make_pipeline(
            SimpleImputer(strategy="median"),
            StandardScaler(),
            LogisticRegression(max_iter=1600, class_weight="balanced", random_state=41),
        ),
        "hist_gradient_boosting": make_pipeline(
            SimpleImputer(strategy="median"),
            HistGradientBoostingClassifier(
                max_iter=140, learning_rate=0.06, max_leaf_nodes=15,
                l2_regularization=1.0, random_state=41,
            ),
        ),
    }
    validation_results = {}
    fitted_candidates = {}
    for name, candidate in candidates.items():
        candidate.fit(train_x, train_y)
        validation_results[name] = evaluate(candidate, validation_x, validation_y)
        fitted_candidates[name] = candidate
    # Select using validation only. The locked test is never used to choose a model.
    selected_name = max(
        validation_results,
        key=lambda name: (
            validation_results[name]["balanced_accuracy_pct"],
            validation_results[name]["macro_f1_pct"],
        ),
    )
    selected_model = candidates[selected_name]
    combined_x = pd.concat([train_x, validation_x])
    combined_y = pd.concat([train_y, validation_y])
    selected_model.fit(combined_x, combined_y)

    # Compare against transparent, non-ML baselines on the identical locked test.
    # The majority class is learned only from train+validation; momentum uses
    # the just-completed candle and never reads the next candle's outcome.
    majority_class = int(combined_y.value_counts().idxmax())
    majority_predictions = np.full(len(test_y), majority_class, dtype=int)
    test_returns = log_return.reindex(test_x.index)
    test_bands = neutral_band.reindex(test_x.index)
    momentum_predictions = np.select(
        [test_returns > test_bands, test_returns < -test_bands],
        [1, -1],
        default=0,
    ).astype(int)
    locked_test_baselines = {
        "majority_class_from_train_validation": {
            "predicted_class": majority_class,
            **evaluate_predictions(test_y, majority_predictions),
        },
        "previous_bar_momentum": {
            "rule": "Predict next-bar direction from the just-completed bar return using the same trailing volatility neutral band.",
            **evaluate_predictions(test_y, momentum_predictions),
        },
    }

    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    artifact = MODEL_DIR / f"{symbol}_historical_research.joblib"
    temporary = artifact.with_suffix(".joblib.tmp")
    joblib.dump(selected_model, temporary)
    os.replace(temporary, artifact)
    return {
        "status": "RESEARCH_ONLY_MODEL_TRAINED",
        "feed_id": FEED_ID,
        "target": "Next M15 Dukascopy BID close-to-close direction",
        "features": int(x.shape[1]),
        "candidate_validation": validation_results,
        "selected_model": selected_name,
        "train_rows": int(len(combined_x)),
        "validation": validation_results[selected_name],
        "locked_chronological_test": evaluate(selected_model, test_x, test_y),
        "locked_test_baselines": locked_test_baselines,
        "train_end": train_x.index[-1].isoformat(),
        "validation_end": validation_x.index[-1].isoformat(),
        "test_start": test_x.index[0].isoformat(),
        "test_end": test_x.index[-1].isoformat(),
        "purged_boundary_bars": 2,
        "artifact": str(artifact),
        "selection_rule": "Highest validation balanced accuracy, then macro F1; locked test held out until selection.",
        "model_used_for_signals": False,
        "model_promotion_allowed": False,
        "note": "Separate historical research model only. Never used for Pocket Option OTC predictions, settlement, or live signals.",
    }


def _research_symbol(symbol: str) -> dict[str, Any]:
    with _connect() as db:
        rows = db.execute(
            """SELECT timestamp,open,high,low,close,volume
            FROM external_fx_candles WHERE feed_id=? AND symbol=?
            ORDER BY timestamp""",
            (FEED_ID, symbol),
        ).fetchall()
    if not rows:
        return {"symbol": symbol, "status": "NO_ARCHIVE", "bars": 0}
    frame = pd.DataFrame([dict(r) for r in rows])
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
    frame = frame.set_index("timestamp").sort_index()
    close = frame["close"]
    ret = close.pct_change()
    body = (frame["close"] - frame["open"]).abs()
    candle_range = (frame["high"] - frame["low"]).replace(0, float("nan"))
    body_ratio = body / candle_range
    upper_wick = frame["high"] - frame[["open", "close"]].max(axis=1)
    lower_wick = frame[["open", "close"]].min(axis=1) - frame["low"]
    doji = body_ratio <= 0.10
    bullish = frame["close"] > frame["open"]
    bearish = frame["close"] < frame["open"]
    prev_bull = bullish.shift(1, fill_value=False)
    prev_bear = bearish.shift(1, fill_value=False)
    bullish_engulf = bullish & prev_bear & (frame["open"] <= frame["close"].shift(1)) & (frame["close"] >= frame["open"].shift(1))
    bearish_engulf = bearish & prev_bull & (frame["open"] >= frame["close"].shift(1)) & (frame["close"] <= frame["open"].shift(1))
    vol = ret.rolling(20, min_periods=10).std()
    vol_base = ret.rolling(96, min_periods=48).std().replace(0, float("nan"))
    vol_ratio = vol / vol_base
    efficiency = (close - close.shift(20)).abs() / close.diff().abs().rolling(20, min_periods=20).sum().replace(0, float("nan"))
    # One-bar-ahead conditional studies are deliberately kept inside this
    # external feed. They describe historical continuation only; they are not
    # broker trades, OTC outcomes, or a live prediction evaluation.
    next_return = close.pct_change().shift(-1)
    def forward_pattern(mask):
        sample = next_return[mask].dropna()
        return {
            "observations": int(len(sample)),
            "next_bar_up": int((sample > 0).sum()),
            "next_bar_down": int((sample < 0).sum()),
            "next_bar_flat": int((sample == 0).sum()),
            "continuation_pct": (
                float(100.0 * (sample > 0).mean()) if len(sample) else None
            ),
            "mean_next_bar_return": float(sample.mean()) if len(sample) else None,
            "median_next_bar_return": float(sample.median()) if len(sample) else None,
        }
    model_research = _train_historical_research_model(symbol, frame)
    report = {
        "status": "HISTORICAL_PATTERN_RESEARCH",
        "model_research": model_research,
        "provider": "Dukascopy",
        "feed_id": FEED_ID,
        "price_basis": _PRICE_BASIS,
        "symbol": symbol,
        "timeframe": "M15",
        "bars": int(len(frame)),
        "first_bar": frame.index[0].isoformat(),
        "last_bar": frame.index[-1].isoformat(),
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
        "pattern_counts": {
            "doji": int(doji.fillna(False).sum()),
            "bullish_engulfing": int(bullish_engulf.fillna(False).sum()),
            "bearish_engulfing": int(bearish_engulf.fillna(False).sum()),
        },
        "next_m15_bar_conditional_study": {
            "doji": forward_pattern(doji),
            "bullish_engulfing": forward_pattern(bullish_engulf),
            "bearish_engulfing": forward_pattern(bearish_engulf),
            "label": "Next M15 Dukascopy BID close-to-close direction; descriptive only.",
        },
        "candle_shape_averages": {
            "body_to_range": float(body_ratio.mean()) if body_ratio.notna().any() else None,
            "upper_wick_to_range": float((upper_wick / candle_range).mean()) if candle_range.notna().any() else None,
            "lower_wick_to_range": float((lower_wick / candle_range).mean()) if candle_range.notna().any() else None,
        },
        "market_structure": {
            "return_volatility": float(ret.std()) if ret.notna().any() else None,
            "high_relative_volatility_bars": int((vol_ratio >= vol_ratio.quantile(0.95)).fillna(False).sum()) if vol_ratio.notna().any() else 0,
            "low_directional_efficiency_bars": int((efficiency <= efficiency.quantile(0.20)).fillna(False).sum()) if efficiency.notna().any() else 0,
        },
        "limitations": [
            "General Dukascopy BID FX reference history, not Pocket Option OTC.",
            "Pattern counts are descriptive research, not evidence of predictive edge.",
            "No payout, broker execution, OTC outcome, or live signal is inferred from this archive.",
        ],
    }
    # Add the cognitive layer after the evidence report is complete. Its
    # persistent memories remain scoped to this external FX feed and symbol.
    from .onebrain_cognition import build_cognitive_review
    report["onebrain_cognition"] = build_cognitive_review(
        DB_PATH, symbol, frame, model_research,
        report["next_m15_bar_conditional_study"],
    )
    with _connect() as db:
        db.execute(
            "INSERT INTO external_fx_research(created_at,feed_id,symbol,report_json) VALUES(?,?,?,?)",
            (report["reviewed_at"], FEED_ID, symbol, json.dumps(report, allow_nan=False)),
        )
    return report


def _review_if_due(symbol: str) -> dict[str, Any] | None:
    now = datetime.now(timezone.utc)
    with _connect() as db:
        row = db.execute(
            "SELECT MAX(created_at) AS reviewed_at FROM external_fx_research WHERE feed_id=? AND symbol=?",
            (FEED_ID, symbol),
        ).fetchone()
    last = row["reviewed_at"] if row else None
    if last:
        try:
            if (now - datetime.fromisoformat(last)).total_seconds() < RESEARCH_INTERVAL_SECONDS:
                return None
        except ValueError:
            pass
    report = _research_symbol(symbol)
    if report.get("status") == "HISTORICAL_PATTERN_RESEARCH":
        with _lock:
            _runtime["last_review_at"] = report.get("reviewed_at")
        log.info("Re-reviewed archived history symbol=%s bars=%s model_status=%s",
                 symbol, report.get("bars"), (report.get("model_research") or {}).get("status"))
        return report
    return None


def archive_status() -> dict[str, Any]:
    _init_db()
    with _connect() as db:
        rows = db.execute(
            "SELECT symbol,next_start,last_success_at,last_error,rows_total FROM external_fx_archive_state ORDER BY symbol"
        ).fetchall()
        total = db.execute(
            "SELECT COUNT(*) FROM external_fx_candles WHERE feed_id=?", (FEED_ID,)
        ).fetchone()[0]
        latest = db.execute(
            "SELECT MAX(timestamp) FROM external_fx_candles WHERE feed_id=?", (FEED_ID,)
        ).fetchone()[0]
        reports = db.execute(
            "SELECT COUNT(*) FROM external_fx_research WHERE feed_id=?", (FEED_ID,)
        ).fetchone()[0]
    with _lock:
        status = dict(_runtime)
    status.update({
        "status": status.get("status", "STARTING"),
        "total_bars": int(total),
        "latest_historical_bar": latest,
        "research_reports": int(reports),
        "instruments": [dict(r) for r in rows],
        "live_signal_allowed": False,
        "execution_validation_allowed": False,
    })
    return status


def _worker_loop():
    _init_db()
    pairs = list(INSTRUMENTS)
    cursor = 0
    with _lock:
        _runtime.update(status="RUNNING", detail="Downloading and reviewing external historical FX reference data; this worker is independent of Telegram and the Pocket Bridge.")
    while not _stop.is_set():
        symbol = pairs[cursor % len(pairs)]
        cursor += 1
        try:
            with _connect() as db:
                state = db.execute(
                    "SELECT next_start FROM external_fx_archive_state WHERE symbol=?", (symbol,)
                ).fetchone()
            start = date.fromisoformat(state["next_start"])
            today = datetime.now(timezone.utc).date()
            # Avoid asking the provider for the still-forming current day.
            if start >= today:
                last_success = state["last_success_at"]
                try:
                    refreshed_recently = (
                        last_success is not None
                        and (datetime.now(timezone.utc) - datetime.fromisoformat(last_success)).total_seconds() < 86400
                    )
                except ValueError:
                    refreshed_recently = False
                if refreshed_recently:
                    # Do not hammer the source when caught up. Still revisit
                    # the saved archive on a six-hour cadence so the brain
                    # continues historical research during live-feed outages.
                    _review_if_due(symbol)
                    _stop.wait(REQUEST_PAUSE_SECONDS)
                    continue
                # Once fully caught up, refresh a rolling 35-day window once
                # per day to capture late provider corrections/new completed bars.
                start = max(START_DATE, today - timedelta(days=35))
                end_exclusive = today
                next_cursor = today
            else:
                end_exclusive = min(_month_after(start), today)
                next_cursor = end_exclusive
            if start >= end_exclusive:
                _stop.wait(REQUEST_PAUSE_SECONDS)
                continue
            frame = _fetch_month(symbol, start, end_exclusive)
            if frame.empty:
                raise RuntimeError(f"No completed M15 bars returned for {symbol} {start} to {end_exclusive}")
            next_start = next_cursor
            inserted = _store_month(symbol, frame, next_start)
            report = _research_symbol(symbol)
            with _lock:
                _runtime.update(
                    status="RUNNING",
                    detail=f"Archived {symbol} Dukascopy BID M15 history and refreshed descriptive pattern research.",
                    last_download_at=datetime.now(timezone.utc).isoformat(),
                    last_review_at=report["reviewed_at"],
                )
            log.info("External history archive symbol=%s rows=%d inserted=%d next=%s total=%d",
                     symbol, len(frame), inserted, next_start, archive_status()["total_bars"])
        except Exception as exc:
            _record_error(symbol, exc)
            # Provider outages must not make the brain idle: if the saved
            # archive is due for review, retrain/evaluate from that history.
            try:
                _review_if_due(symbol)
            except Exception:
                log.exception("Historical archive re-review failed symbol=%s", symbol)
            with _lock:
                _runtime.update(status="RETRYING", detail=f"Historical archive request failed for {symbol}; saved data remains intact and scheduled archive research continues.")
            log.warning("External history archive failed symbol=%s error=%s detail=%s", symbol, type(exc).__name__, str(exc)[:300])
            _stop.wait(RETRY_SECONDS)
            continue
        _stop.wait(REQUEST_PAUSE_SECONDS)


def start_worker() -> dict[str, str]:
    global _thread
    _stop.clear()
    _init_db()
    if _thread is None or not _thread.is_alive():
        _thread = threading.Thread(target=_worker_loop, name="phoenix-external-fx-history", daemon=True)
        _thread.start()
    return {"status": "RUNNING", "detail": "Independent historical FX archive/research worker started."}


def stop_worker() -> dict[str, str]:
    _stop.set()
    return {"status": "STOPPING"}


def latest_reports() -> dict[str, Any]:
    _init_db()
    result = {}
    with _connect() as db:
        rows = db.execute(
            """SELECT symbol,report_json FROM external_fx_research r
            WHERE feed_id=? AND created_at=(SELECT MAX(created_at) FROM external_fx_research
            WHERE feed_id=r.feed_id AND symbol=r.symbol)""",
            (FEED_ID,),
        ).fetchall()
    for row in rows:
        result[row["symbol"]] = json.loads(row["report_json"])
    return result

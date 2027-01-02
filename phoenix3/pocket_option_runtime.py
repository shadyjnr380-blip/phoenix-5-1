"""Canonical Pocket Option DEMO OTC runtime.

Only authenticated EURUSD_otc ticks received from the PHOENIX bridge are used.
Training candidates are OTC-only, evaluated chronologically, and promoted only
after the locked-test gate passes. Telegram never runs inference.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import threading
from contextlib import contextmanager
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

log = logging.getLogger("phoenix3.pocket_option_runtime")
DB_PATH = Path(os.environ.get("ENGINE30_JOURNAL_DB", "/data/engine30pro_journal.sqlite3"))
MODEL_DIR = Path(os.environ.get("PHOENIX_OTC_MODEL_DIR", "/data/phoenix3_pocket_option_otc_models"))
CANDIDATE_DIR = Path(os.environ.get("PHOENIX_OTC_CANDIDATE_DIR", "/data/phoenix3_pocket_option_otc_candidates"))
REVIEW_DIR = Path(os.environ.get("PHOENIX_OTC_REVIEW_DIR", "/data/phoenix3_pocket_option_otc_reviews"))
FEED_ID = "POCKET_OPTION_DEMO_OTC_V1"
MIN_M15_BARS = int(os.environ.get("PHOENIX_OTC_MIN_M15_BARS", "1500"))
PAYOUT_ASSUMPTION = float(os.environ.get("PHOENIX_OTC_PAYOUT_ASSUMPTION", "0.80"))

_lock = threading.RLock()
_signal_thread = None
_training_thread = None
_signal_stop = threading.Event()
_training_stop = threading.Event()
_runtime = {
    "signals": {"status": "STOPPED", "detail": "Signal worker is stopped."},
    "training": {"status": "IDLE", "detail": "Learning is disabled.", "candidate": "None"},
    "last_review": None,
}


@contextmanager
def _db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def _utc():
    return datetime.now(timezone.utc).isoformat()


def _state_get(key, default=None):
    with _db() as con:
        con.execute("CREATE TABLE IF NOT EXISTS phoenix_runtime_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        row = con.execute("SELECT value FROM phoenix_runtime_state WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def _state_set(key, value):
    with _db() as con:
        con.execute("CREATE TABLE IF NOT EXISTS phoenix_runtime_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        con.execute(
            "INSERT INTO phoenix_runtime_state(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )


def feed_status(account_mode="DEMO", symbol="EURUSD_OTC"):
    mode = str(account_mode).upper()
    market = str(symbol).upper()
    if mode not in {"DEMO", "LIVE"} or not __import__("re").fullmatch(r"[A-Z]{6}(_OTC)?", market):
        return {"status": "REJECTED", "detail": "Invalid market feed selector."}
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    with _db() as con:
        try:
            heartbeat = con.execute(
                "SELECT authenticated,websocket_connected,websocket_host,last_seen_at FROM market_feed_heartbeats WHERE account_mode=? AND symbol=?",
                (mode, market),
            ).fetchone()
            latest = con.execute(
                "SELECT MAX(timestamp_ms) AS latest_ms FROM market_feed_ticks WHERE account_mode=? AND symbol=?",
                (mode, market),
            ).fetchone()
            if heartbeat is not None and latest is not None and latest["latest_ms"] is not None:
                tick_age = now_ms - int(latest["latest_ms"])
                heartbeat_age = now_ms - int(datetime.fromisoformat(heartbeat["last_seen_at"]).timestamp() * 1000)
                host = str(heartbeat["websocket_host"]).lower()
                if not (host == "po.market" or host.endswith(".po.market") or host == "pocketoption.com" or host.endswith(".pocketoption.com")):
                    return {"status":"REJECTED","detail":"Pocket Option host is not allow-listed."}
                if not heartbeat["authenticated"] or not heartbeat["websocket_connected"] or tick_age < -5000 or tick_age > 20000 or heartbeat_age > 30000:
                    return {"status":"STALE / OFFLINE","detail":f"{mode} {market} feed is stale or unauthenticated ({tick_age} ms)."}
                return {"status":"CONNECTED","detail":f"Verified {mode} {market} feed fresh ({tick_age} ms old)."}
        except sqlite3.OperationalError:
            pass
        if mode != "DEMO" or market != "EURUSD_OTC":
            return {"status":"NOT CONNECTED","detail":f"No verified {mode} {market} feed has reached the cloud."}
        heartbeat = con.execute("SELECT authenticated,websocket_connected,websocket_host,last_seen_at FROM otc_feed_heartbeat WHERE id=1").fetchone()
        latest = con.execute("SELECT MAX(timestamp_ms) AS latest_ms FROM otc_ticks WHERE symbol='EURUSD_otc'").fetchone()
    if heartbeat is None or latest is None or latest["latest_ms"] is None:
        return {"status":"NOT CONNECTED","detail":f"No authenticated {mode} {market} feed has reached the cloud."}
    tick_age = now_ms-int(latest["latest_ms"])
    try:
        heartbeat_age = now_ms-int(datetime.fromisoformat(heartbeat["last_seen_at"]).timestamp()*1000)
    except (TypeError,ValueError):
        return {"status":"STALE / OFFLINE","detail":"Feed heartbeat timestamp is invalid."}
    host = str(heartbeat["websocket_host"]).lower()
    if not (host == "po.market" or host.endswith(".po.market") or host == "pocketoption.com" or host.endswith(".pocketoption.com")):
        return {"status":"REJECTED","detail":"Unexpected Pocket Option WebSocket host."}
    if not heartbeat["authenticated"] or not heartbeat["websocket_connected"] or tick_age < -5000 or tick_age > 20000 or heartbeat_age > 30000:
        return {"status":"STALE / OFFLINE","detail":f"{mode} {market} feed is stale or unauthenticated."}
    return {"status":"CONNECTED","detail":f"Pocket Option {mode} {market} feed fresh ({tick_age} ms old)."}


def load_verified_candles(account_mode="DEMO", symbol="EURUSD_OTC", timeframe_s=900):
    """Return M1 execution bars and the selected chart timeframe for one isolated feed."""
    mode, market = str(account_mode).upper(), str(symbol).upper()
    try:
        selected_period = int(timeframe_s)
    except (TypeError, ValueError):
        return pd.DataFrame(), pd.DataFrame()
    if (mode not in {"DEMO","LIVE"} or not __import__("re").fullmatch(r"[A-Z]{6}(_OTC)?", market)
            or selected_period not in {60,300,900,1800,3600,14400,86400}):
        return pd.DataFrame(), pd.DataFrame()
    with _db() as con:
        try:
            ticks = con.execute(
                """SELECT timestamp_ms,price FROM market_feed_ticks
                WHERE account_mode=? AND symbol=? ORDER BY timestamp_ms""", (mode,market)
            ).fetchall()
            history = con.execute(
                """SELECT timeframe_s,timestamp_s,open,high,low,close FROM market_feed_candles
                WHERE account_mode=? AND symbol=? ORDER BY timeframe_s,timestamp_s""", (mode,market)
            ).fetchall()
            if not ticks and not history and mode == "DEMO" and market == "EURUSD_OTC":
                raise sqlite3.OperationalError("legacy archive fallback")
        except sqlite3.OperationalError:
            ticks = con.execute(
                """SELECT timestamp_ms,price FROM otc_ticks
                WHERE symbol='EURUSD_otc' AND source='Pocket Option EUR/USD OTC'
                ORDER BY timestamp_ms"""
            ).fetchall()
            history = con.execute(
                """SELECT timeframe_s,timestamp_s,open,high,low,close FROM otc_history_candles
                WHERE symbol='EURUSD_otc' AND source='Pocket Option EUR/USD OTC'
                ORDER BY timeframe_s,timestamp_s"""
            ).fetchall()
    current_minute = pd.Timestamp.now(tz="UTC").floor("min")
    m1_parts = []
    history_m15_parts = []
    if history:
        hdf = pd.DataFrame([dict(row) for row in history])
        for period in {60, selected_period}:
            part = hdf[hdf["timeframe_s"] == period].copy()
            if part.empty:
                continue
            part["timestamp"] = pd.to_datetime(part["timestamp_s"], unit="s", utc=True)
            part = part.set_index("timestamp")[["open", "high", "low", "close"]].sort_index()
            part = part[(part.index + pd.Timedelta(seconds=period)) <= current_minute]
            if period == 60:
                m1_parts.append(part)
            else:
                part.index = part.index + pd.Timedelta(seconds=period)
                history_m15_parts.append(part)
    if ticks:
        frame = pd.DataFrame([(int(row["timestamp_ms"]), float(row["price"])) for row in ticks], columns=["timestamp_ms", "price"])
        frame = frame.drop_duplicates(["timestamp_ms", "price"]).sort_values("timestamp_ms")
        idx = pd.to_datetime(frame["timestamp_ms"], unit="ms", utc=True)
        series = pd.Series(frame["price"].to_numpy(dtype=float), index=idx).sort_index()
        live_m1 = series.resample("1min", label="left", closed="left").ohlc().dropna()
        live_m1 = live_m1[(live_m1.index + pd.Timedelta(minutes=1)) <= current_minute]
        m1_parts.append(live_m1)
    if not m1_parts:
        # Keep independently archived M15 chart history available for regime
        # and unpredictability analysis even when M1 execution history is absent.
        empty_m1 = pd.DataFrame(
            columns=["open", "high", "low", "close"],
            index=pd.DatetimeIndex([], tz="UTC", name="timestamp"),
        )
        archived_m15 = (
            pd.concat(history_m15_parts).sort_index()
            if history_m15_parts else empty_m1.copy()
        )
        if not archived_m15.empty:
            archived_m15 = archived_m15[~archived_m15.index.duplicated(keep="last")].dropna()
        return empty_m1, archived_m15
    m1 = pd.concat(m1_parts).sort_index()
    m1 = m1[~m1.index.duplicated(keep="last")]
    m1 = m1[["open", "high", "low", "close"]].dropna()
    if m1.empty:
        return m1, pd.DataFrame()
    rule = f"{selected_period}s"
    chart_live = m1.resample(rule, label="right", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last"}
    )
    counts = m1["close"].resample(rule, label="right", closed="left").count()
    chart_live = chart_live[counts == selected_period // 60].dropna()
    chart_parts = history_m15_parts + ([chart_live] if not chart_live.empty else [])
    chart = pd.concat(chart_parts).sort_index() if chart_parts else pd.DataFrame()
    if not chart.empty:
        chart = chart[~chart.index.duplicated(keep="last")].dropna()
    return m1, chart


def _has_champion():
    return (MODEL_DIR / "EURUSD_report.json").is_file()


def model_status():
    report_path = MODEL_DIR / "EURUSD_report.json"
    if not report_path.is_file():
        return {"status": "NOT TRAINED", "detail": "No promoted Pocket Option OTC-only champion exists."}
    try:
        report = json.loads(report_path.read_text())
    except Exception:
        return {"status": "INVALID", "detail": "Champion report cannot be read; signal start is blocked."}
    if report.get("feed_type") != FEED_ID:
        return {"status": "REJECTED", "detail": "Champion feed type does not match authenticated Pocket Option DEMO OTC."}
    return {
        "status": "READY",
        "detail": "Promoted Pocket Option DEMO OTC champion is loaded.",
        "model_version": report.get("version"),
        "feed_type": FEED_ID,
        "trained_at": report.get("created_at") or report.get("generated_at"),
    }


def signal_status():
    with _lock:
        return dict(_runtime["signals"])


def training_status():
    with _lock:
        status = dict(_runtime["training"])
    m1, m15 = load_verified_candles()
    feed = feed_status()
    status["verified_m1_bars"] = int(len(m1))
    status["verified_m15_bars"] = int(len(m15))
    status["minimum_m15_bars_for_training"] = MIN_M15_BARS
    status["feed"] = feed["status"]
    status["data_mode"] = (
        "LIVE_AND_ARCHIVE" if feed["status"] == "CONNECTED"
        else "HISTORICAL_ARCHIVE"
    )
    status["last_training_at"] = _state_get("last_training_at")
    status["last_archive_review"] = _state_get("last_archive_review_at")
    status["last_candidate_report"] = json.loads(
        _state_get("last_candidate_report", "{}") or "{}"
    )
    try:
        import httpx
        archive_url = os.environ.get("PHOENIX_EXTERNAL_HISTORY_URL", "").rstrip("/")
        archive_token = os.environ.get("PHOENIX_ARCHIVE_API_TOKEN", "")
        if archive_url:
            headers = {"Authorization": f"Bearer {archive_token}"} if archive_token else {}
            with httpx.Client(timeout=5.0) as client:
                archive_response = client.get(archive_url + "/api/archive/status", headers=headers)
                archive_response.raise_for_status()
                research_response = client.get(archive_url + "/api/archive/research", headers=headers)
                research_response.raise_for_status()
            status["external_market_archive"] = archive_response.json()
            status["external_market_research"] = research_response.json()
        else:
            from .external_history_archive import archive_status, latest_reports
            status["external_market_archive"] = archive_status()
            status["external_market_research"] = latest_reports()
    except Exception as exc:
        status["external_market_archive"] = {
            "status": "REMOTE_UNAVAILABLE",
            "detail": f"External historical research archive is not reachable ({type(exc).__name__}); OTC learning remains separate.",
            "live_signal_allowed": False,
            "execution_validation_allowed": False,
        }
        status["external_market_research"] = {}
    return status


def selected_feed():
    """Return the most recently relayed, explicitly selected Pocket Option feed."""
    with _db() as con:
        try:
            row = con.execute(
                "SELECT account_mode,symbol,timeframe_s,last_seen_at FROM market_feed_heartbeats ORDER BY last_seen_at DESC LIMIT 1"
            ).fetchone()
        except sqlite3.OperationalError:
            row = None
    if row is None:
        return {"account_mode":"DEMO","symbol":"EURUSD_OTC","timeframe_s":900,"legacy":True}
    return {"account_mode":row["account_mode"],"symbol":row["symbol"],
            "timeframe_s":int(row["timeframe_s"]),"legacy":False}


def prediction_route_status(account_mode, symbol, timeframe_s):
    mode, market = str(account_mode).upper(), str(symbol).upper()
    try:
        period = int(timeframe_s)
    except (TypeError, ValueError):
        period = 0
    if (mode, market, period) != ("DEMO", "EURUSD_OTC", 900):
        return {"status":"BLOCKED","detail":"No separately trained and promoted OneBrain champion exists for this exact account mode, pair and candle timeframe."}
    model = model_status()
    return {"status":"READY" if model.get("status") == "READY" else "BLOCKED",
            "detail":model.get("detail","Matching model is not ready.")}


def _signal_loop():
    from .engine import predict_latest
    last_candle = _state_get("last_signal_candle", "")
    last_settlement_check = 0.0
    with _lock:
        _runtime["signals"] = {"status": "RUNNING", "detail": "Watching verified Pocket Option EUR/USD OTC M15 closes."}
    while not _signal_stop.is_set():
        try:
            if time.time() - last_settlement_check >= 30:
                resolve_expired_predictions()
                last_settlement_check = time.time()
            selected = selected_feed()
            route = prediction_route_status(selected["account_mode"], selected["symbol"], selected["timeframe_s"])
            if route["status"] != "READY":
                with _lock:
                    _runtime["signals"] = {"status": "WAITING FOR MATCHING MODEL", "detail": route["detail"]}
                _signal_stop.wait(2)
                continue
            feed = feed_status(selected["account_mode"], selected["symbol"])
            if feed["status"] != "CONNECTED":
                with _lock:
                    _runtime["signals"] = {"status": "PAUSED", "detail": feed["detail"]}
                _signal_stop.wait(2)
                continue
            if not _has_champion():
                with _lock:
                    _runtime["signals"] = {"status": "WAITING FOR OTC MODEL", "detail": "No promoted OTC-only champion exists. Start Learning and wait for validated training data."}
                _signal_stop.wait(5)
                continue
            m1, m15 = load_verified_candles(selected["account_mode"], selected["symbol"], selected["timeframe_s"])
            if m15.empty or m1.empty:
                _signal_stop.wait(2)
                continue
            close_time = m15.index[-1]
            candle_key = close_time.isoformat()
            if candle_key == last_candle:
                _signal_stop.wait(2)
                continue
            now = datetime.now(timezone.utc)
            close_dt = close_time.to_pydatetime()
            if now > close_dt + timedelta(seconds=30):
                last_candle = candle_key
                _state_set("last_signal_candle", last_candle)
                _signal_stop.wait(2)
                continue
            prediction = predict_latest(
                "EURUSD", m15, model_dir=str(MODEL_DIR),
                expected_feed_type=FEED_ID, execution_m1=m1,
            )
            integrity = prediction.get("data_integrity", {})
            if not integrity.get("healthy", False):
                with _lock:
                    _runtime["signals"] = {"status": "WAITING FOR CLEAN DATA", "detail": "Latest M15/M1 data-integrity checks failed; no signal was journaled."}
                last_candle = candle_key
                _state_set("last_signal_candle", last_candle)
                _signal_stop.wait(2)
                continue
            direction = str(prediction.get("directional_forecast", "WAIT")).upper()
            if direction not in {"BUY", "SELL", "WAIT"}:
                direction = "WAIT"
            created_at = close_dt.isoformat()
            expiry_at = (close_dt + timedelta(minutes=16)).isoformat()
            confidence = prediction.get("forecast_confidence")
            with _db() as con:
                con.execute(
                    """INSERT OR IGNORE INTO predictions
                    (created_at,symbol,direction,expiry_at,entry_price,confidence,source,outcome)
                    VALUES(?,?,?,?,NULL,?,?, 'PENDING')""",
                    (created_at, "EURUSD_otc", direction, expiry_at,
                     float(confidence) if confidence is not None else None,
                     "Pocket Option EUR/USD OTC"),
                )
            last_candle = candle_key
            _state_set("last_signal_candle", last_candle)
            with _lock:
                _runtime["signals"] = {"status": "RUNNING", "detail": f"Journaled {direction} for M15 close {close_dt:%H:%M UTC}; scheduled entry +60s, expiry +15m."}
        except Exception as exc:
            log.warning("OTC signal cycle failed: %s", type(exc).__name__)
            with _lock:
                _runtime["signals"] = {"status": "ERROR", "detail": f"Signal cycle failed ({type(exc).__name__}); retrying without alternate feed."}
        _signal_stop.wait(2)
    with _lock:
        _runtime["signals"] = {"status": "STOPPED", "detail": "Signal worker stopped by user."}


def start_signal_loop():
    global _signal_thread
    # ON means activate the canonical prediction worker. It remains alive and
    # reports a waiting state until genuine fresh OTC data and a validated
    # champion are available; it never substitutes another feed or model.
    _signal_stop.clear()
    _state_set("signals_enabled", "1")
    if _signal_thread is None or not _signal_thread.is_alive():
        _signal_thread = threading.Thread(target=_signal_loop, name="phoenix-otc-signals", daemon=True)
        _signal_thread.start()
    return {"status": "RUNNING"}


def stop_signal_loop():
    _state_set("signals_enabled", "0")
    _signal_stop.set()
    return {"status": "STOPPING"}


def _has_locked_month_history(m15):
    if m15.empty:
        return False
    months = m15.index.to_period("M")
    latest_month = months[-1]
    locked_rows = int((months == latest_month).sum())
    development_rows = int((months < latest_month).sum())
    return locked_rows >= 50 and development_rows >= 500


def _candidate_data_ready(m1, m15):
    """Candidate training requires matching OTC M15 context and M1 execution history."""
    return bool(
        len(m15) >= MIN_M15_BARS
        and len(m1) >= MIN_M15_BARS * 15
        and _has_locked_month_history(m15)
    )


def _candidate_passes(report):
    metrics = report.get("forced_direction_test", {})
    wins = int(metrics.get("wins", 0) or 0)
    losses = int(metrics.get("losses", 0) or 0)
    decisive = wins + losses
    interval = metrics.get("accuracy_wilson_95_pct_excluding_ties") or [None, None]
    lower = interval[0]
    accuracy = metrics.get("accuracy_pct_excluding_ties")
    expectancy = metrics.get("expectancy_per_stake")
    sides = report.get("qualified_side_validation", {})
    at_least_one_side_validated = any(bool(v.get("validated")) for v in sides.values() if isinstance(v, dict))
    return bool(
        decisive >= 30 and accuracy is not None and float(accuracy) >= 60.0
        and lower is not None and float(lower) > 50.0
        and expectancy is not None and float(expectancy) > 0
        and at_least_one_side_validated
    )


def _write_archive_market_review(m15, m1, feed):
    """Describe historical OTC conditions even when execution data is unavailable.

    This report identifies caution zones, not verified prediction failures. It
    never invents outcomes or treats stale candles as current market prices.
    """
    if len(m15) < 50:
        return None
    close = pd.to_numeric(m15["close"], errors="coerce")
    high = pd.to_numeric(m15["high"], errors="coerce")
    low = pd.to_numeric(m15["low"], errors="coerce")
    log_return = (close / close.shift(1)).apply(
        lambda value: __import__("math").log(value) if pd.notna(value) and value > 0 else float("nan")
    )
    efficiency = (
        (close - close.shift(20)).abs()
        / close.diff().abs().rolling(20, min_periods=20).sum().replace(0, float("nan"))
    )
    volatility = log_return.rolling(20, min_periods=20).std()
    volatility_base = log_return.rolling(96, min_periods=48).std().replace(0, float("nan"))
    volatility_ratio = volatility / volatility_base
    range_pct = (high - low) / close.replace(0, float("nan"))
    high_vol = volatility_ratio >= volatility_ratio.quantile(0.95)
    low_efficiency = efficiency <= efficiency.quantile(0.20)
    extreme_range = range_pct >= range_pct.quantile(0.99)
    report = {
        "status": "ARCHIVE_PATTERN_REVIEW",
        "source": "Pocket Option EUR/USD OTC stored chart history",
        "feed_status": feed.get("status"),
        "reviewed_at": _utc(),
        "first_candle": m15.index[0].isoformat(),
        "last_candle": m15.index[-1].isoformat(),
        "m15_bars": int(len(m15)),
        "m1_execution_bars": int(len(m1)),
        "caution_zones": {
            "relative_high_volatility_bars": int(high_vol.fillna(False).sum()),
            "low_directional_efficiency_bars": int(low_efficiency.fillna(False).sum()),
            "extreme_range_bars": int(extreme_range.fillna(False).sum()),
        },
        "interpretation": [
            "High relative volatility can make short-horizon direction less stable.",
            "Low directional efficiency can indicate choppy or mean-reverting conditions.",
            "Extreme candle ranges can indicate abnormal movement and should reduce confidence.",
        ],
        "confirmed_model_failures": "NOT_ESTABLISHED_BY_OHLC_ONLY_REVIEW",
        "execution_validation": (
            "AVAILABLE_FROM_ARCHIVED_M1" if len(m1) else
            "UNAVAILABLE: M1 execution candles are needed to verify the scheduled +60s entry and +15m expiry."
        ),
        "live_prediction_allowed": False,
        "note": "Historical review only. These are caution zones, not proof of prediction failure or live market conditions.",
    }
    REVIEW_DIR.mkdir(parents=True, exist_ok=True)
    (REVIEW_DIR / "latest_archive_market_review.json").write_text(
        json.dumps(report, indent=2, allow_nan=False)
    )
    _state_set("last_archive_review_at", report["reviewed_at"])
    _state_set("last_archive_market_review", json.dumps(report, allow_nan=False))
    return report


def _training_loop():
    from .engine import research
    research_interval = max(
        3600, int(os.environ.get("PHOENIX_OTC_RESEARCH_INTERVAL_SECONDS", "21600"))
    )
    while not _training_stop.is_set():
        try:
            run_daily_review()
            feed = feed_status()
            m1, m15 = load_verified_candles()
            archive_review = _write_archive_market_review(m15, m1, feed)

            if len(m15) < MIN_M15_BARS:
                if archive_review:
                    detail = (
                        f"Historical pattern review completed on {len(m15)} stored M15 OTC candles. "
                        f"Full supervised candidate training still needs {MIN_M15_BARS} M15 bars, "
                        f"at least {MIN_M15_BARS * 15} matching M1 execution bars, and a locked-month test set. "
                        "No live prediction is produced from this historical-only review."
                    )
                    status = "ARCHIVE REVIEW ONLY"
                else:
                    detail = (
                        f"Only {len(m15)} verified historical M15 bars are archived; "
                        f"{MIN_M15_BARS} are required for candidate training. "
                        "The worker is checking the archive again automatically."
                    )
                    status = "COLLECTING HISTORICAL OTC DATA"
                with _lock:
                    _runtime["training"] = {
                        "status": status,
                        "detail": detail,
                        "candidate": "Historical archive retained; no candidate promoted.",
                        "archive_review": archive_review,
                    }
                _training_stop.wait(300)
                continue

            if not _candidate_data_ready(m1, m15):
                detail = (
                    f"Historical archive review completed on {len(m15)} M15 bars and "
                    f"{len(m1)} M1 execution bars. Candidate training requires "
                    f"{MIN_M15_BARS} M15 bars, at least {MIN_M15_BARS * 15} M1 bars, "
                    "and a prior-month development set plus 50+ newest-month lockbox bars. "
                    "No substitute feed or fabricated execution outcomes are used."
                )
                with _lock:
                    _runtime["training"] = {
                        "status": "ARCHIVE REVIEW ONLY",
                        "detail": detail,
                        "candidate": "Waiting for sufficient verified Pocket Option OTC execution history.",
                        "archive_review": archive_review,
                    }
                _training_stop.wait(300)
                continue

            last_training_at = _state_get("last_training_at", "")
            if last_training_at:
                try:
                    elapsed = (
                        datetime.now(timezone.utc)
                        - datetime.fromisoformat(last_training_at)
                    ).total_seconds()
                except ValueError:
                    elapsed = research_interval
                if elapsed < research_interval:
                    _training_stop.wait(min(300, max(30, research_interval - elapsed)))
                    continue

            candidate = CANDIDATE_DIR / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            candidate.mkdir(parents=True, exist_ok=True)
            data_mode = "LIVE + HISTORICAL OTC ARCHIVE" if feed["status"] == "CONNECTED" else "HISTORICAL OTC ARCHIVE"
            with _lock:
                _runtime["training"] = {
                    "status": "TRAINING FROM " + ("LIVE/ARCHIVED DATA" if feed["status"] == "CONNECTED" else "STORED HISTORICAL DATA"),
                    "detail": f"Researching an OTC-only candidate from {len(m15)} M15 and {len(m1)} M1 archived bars. Data mode: {data_mode}.",
                    "candidate": str(candidate),
                    "data_mode": data_mode,
                }
            report = research(
                "EURUSD", m15, payout=PAYOUT_ASSUMPTION, expiry_bars=1,
                neutral_move=0.0, output_dir=str(candidate), feed_type=FEED_ID,
                execution_m1=m1, entry_lead_seconds=60, expiry_minutes=15,
            )
            passed = _candidate_passes(report)
            if passed:
                MODEL_DIR.mkdir(parents=True, exist_ok=True)
                archive = MODEL_DIR / "previous_champion"
                if archive.exists():
                    shutil.rmtree(archive)
                if any(MODEL_DIR.iterdir()):
                    archive.mkdir(parents=True, exist_ok=True)
                    for item in list(MODEL_DIR.iterdir()):
                        if item.name != "previous_champion":
                            target = archive / item.name
                            if item.is_file():
                                shutil.copy2(item, target)
                for item in candidate.iterdir():
                    if item.is_file():
                        shutil.copy2(item, MODEL_DIR / item.name)
                status = "CANDIDATE PROMOTED"
                detail = "OTC-only candidate passed locked-test promotion gates; previous champion archived."
            else:
                status = "CANDIDATE REJECTED"
                detail = "Candidate did not pass minimum sample, directional accuracy, Wilson lower-bound, positive-expectancy and side-validation gates. Champion unchanged."
            trained_at = _utc()
            _state_set("last_training_at", trained_at)
            _state_set("last_candidate_report", json.dumps({
                "status": status, "detail": detail, "rows_total": report.get("rows_total"),
                "forced_direction_test": report.get("forced_direction_test"),
                "qualified_side_validation": report.get("qualified_side_validation"),
                "candidate_path": str(candidate),
                "data_mode": data_mode,
                "feed_status_at_training": feed["status"],
                "trained_at": trained_at,
            }, allow_nan=False))
            with _lock:
                _runtime["training"] = {
                    "status": status, "detail": detail, "candidate": str(candidate),
                    "data_mode": data_mode, "last_training_at": trained_at,
                }
        except Exception as exc:
            log.warning("OTC candidate training failed: %s", type(exc).__name__)
            with _lock:
                _runtime["training"] = {
                    "status": "RETRYING",
                    "detail": f"OTC historical/live candidate research failed ({type(exc).__name__}); champion unchanged.",
                    "candidate": "No promotion",
                }
            _training_stop.wait(300)
            continue
        _training_stop.wait(min(300, research_interval))
    with _lock:
        _runtime["training"] = {
            "status": "STOPPED",
            "detail": "Continuous learning disabled by user.",
            "candidate": "No automatic promotion while disabled.",
        }


def start_training_job():
    global _training_thread
    _training_stop.clear()
    _state_set("training_enabled", "1")
    if _training_thread is None or not _training_thread.is_alive():
        _training_thread = threading.Thread(target=_training_loop, name="phoenix-otc-training", daemon=True)
        _training_thread.start()
    return {"status": "QUEUED", "detail": "Continuous OTC-only training enabled; worker will wait for enough verified data."}


def stop_training_job():
    _state_set("training_enabled", "0")
    _training_stop.set()
    return {"status": "STOPPING"}


def resolve_expired_predictions(update_callback=None):
    m1, _ = load_verified_candles()
    if m1.empty:
        return 0
    now = datetime.now(timezone.utc)
    with _db() as con:
        rows = con.execute(
            "SELECT id,created_at,expiry_at,direction FROM predictions WHERE outcome='PENDING' AND expiry_at<=? ORDER BY expiry_at LIMIT 500",
            (now.isoformat(),),
        ).fetchall()
    resolved = 0
    for row in rows:
        close_time = datetime.fromisoformat(row["created_at"])
        entry_time = close_time + timedelta(minutes=1)
        expiry_bar = entry_time + timedelta(minutes=14)
        if entry_time not in m1.index or expiry_bar not in m1.index:
            continue
        entry_price = float(m1.loc[entry_time]["open"])
        exit_price = float(m1.loc[expiry_bar]["close"])
        side = row["direction"]
        if side not in {"BUY", "SELL"}:
            outcome = "DRAW"
        else:
            move = (exit_price - entry_price) * (1 if side == "BUY" else -1)
            outcome = "PASS" if move > 0 else ("FAIL" if move < 0 else "DRAW")
        detail = f"Pocket Option EUR/USD OTC M1 open-to-close settlement; entry={entry_price:.6f}; exit={exit_price:.6f}."
        if update_callback is not None:
            update_callback(int(row["id"]), outcome, exit_price, detail, entry_price=entry_price)
        else:
            with _db() as con:
                con.execute(
                    "UPDATE predictions SET entry_price=?,exit_price=?,outcome=?,result_detail=? WHERE id=? AND outcome='PENDING'",
                    (entry_price, exit_price, outcome, detail, int(row["id"])),
                )
        resolved += 1
    return resolved

def run_daily_review():
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if _state_get("last_daily_review_day", "") == today:
        return None
    with _db() as con:
        rows = [dict(row) for row in con.execute(
            "SELECT * FROM predictions WHERE date(created_at)=date('now') ORDER BY created_at"
        ).fetchall()]
    report = analyze_daily_results(rows)
    report["reviewed_at"] = _utc()
    REVIEW_DIR.mkdir(parents=True, exist_ok=True)
    (REVIEW_DIR / f"{today}.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    _state_set("last_daily_review_day", today)
    _state_set("last_daily_review", json.dumps(report, allow_nan=False))
    with _lock:
        _runtime["last_review"] = report
    return report


def analyze_daily_results(rows):
    decisive = [r for r in rows if r.get("outcome") in {"PASS", "FAIL"}]
    wins = sum(r.get("outcome") == "PASS" for r in decisive)
    losses = len(decisive) - wins
    ties = sum(r.get("outcome") == "DRAW" for r in rows)
    accuracy = (100.0 * wins / len(decisive)) if decisive else None
    return {
        "source": "Pocket Option EUR/USD OTC",
        "forecasts": len(rows), "wins": wins, "losses": losses, "ties": ties,
        "decisive_accuracy_pct": accuracy,
        "note": "Daily review is descriptive only. It does not change champion weights or promote a model.",
    }


def resume_background_services():
    """Resume independent research workers; signal delivery remains separately gated."""
    # OTC-specific learning and public FX historical research are independent
    # background responsibilities. The external archive is descriptive only;
    # it never feeds OTC settlement or authorizes live signals.
    start_training_job()
    if not os.environ.get("PHOENIX_EXTERNAL_HISTORY_URL"):
        try:
            from .external_history_archive import start_worker
            start_worker()
        except Exception:
            log.exception("Local external historical research worker could not start")
    if _state_get("signals_enabled", "0") == "1" and _has_champion():
        start_signal_loop()

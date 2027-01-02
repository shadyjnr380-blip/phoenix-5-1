"""Authenticated fail-closed control API for the PHOENIX 3.0 PRO dashboard.

Signal and OTC-training adapters are deliberately fail-closed: until the
Pocket Option cloud feed and OTC-only training pipeline are installed and
validated, start requests are rejected rather than producing simulated status.
"""
from __future__ import annotations

import os
import sqlite3
import hmac
import hashlib
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent
WEB = ROOT
app = FastAPI(title="PHOENIX 3.0 PRO Control API", docs_url=None, redoc_url=None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://appassets.androidplatform.net"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
_lock = threading.RLock()

DB_PATH = Path(os.getenv("ENGINE30_JOURNAL_DB", "/tmp/engine30pro_journal.sqlite3"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

def _db():
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    return con

def _init_db():
    with _db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS predictions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                symbol TEXT NOT NULL,
                direction TEXT NOT NULL,
                expiry_at TEXT NOT NULL,
                entry_price REAL,
                confidence REAL,
                source TEXT NOT NULL,
                outcome TEXT NOT NULL DEFAULT 'PENDING',
                exit_price REAL,
                result_detail TEXT
            )
        """)
        prediction_columns = {row["name"]: row for row in con.execute("PRAGMA table_info(predictions)").fetchall()}
        if prediction_columns.get("entry_price") and int(prediction_columns["entry_price"]["notnull"]) == 1:
            con.execute("ALTER TABLE predictions RENAME TO predictions_legacy")
            con.execute("""
                CREATE TABLE predictions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
                    symbol TEXT NOT NULL, direction TEXT NOT NULL, expiry_at TEXT NOT NULL,
                    entry_price REAL, confidence REAL, source TEXT NOT NULL,
                    outcome TEXT NOT NULL DEFAULT 'PENDING', exit_price REAL, result_detail TEXT
                )
            """)
            con.execute("""INSERT INTO predictions
                (id,created_at,symbol,direction,expiry_at,entry_price,confidence,source,outcome,exit_price,result_detail)
                SELECT id,created_at,symbol,direction,expiry_at,entry_price,confidence,source,outcome,exit_price,result_detail
                FROM predictions_legacy""")
            con.execute("DROP TABLE predictions_legacy")
        con.execute("CREATE INDEX IF NOT EXISTS idx_predictions_created ON predictions(created_at)")
        con.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_predictions_symbol_candle_source ON predictions(symbol,created_at,source)")
        con.execute("""
            CREATE TABLE IF NOT EXISTS otc_ticks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                timestamp_ms INTEGER NOT NULL,
                price REAL NOT NULL,
                received_at TEXT NOT NULL,
                source TEXT NOT NULL,
                websocket_host TEXT NOT NULL,
                UNIQUE(symbol, timestamp_ms, price)
            )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_otc_ticks_time ON otc_ticks(timestamp_ms)")
        con.execute("""
            CREATE TABLE IF NOT EXISTS otc_history_candles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                timeframe_s INTEGER NOT NULL,
                timestamp_s INTEGER NOT NULL,
                open REAL NOT NULL,
                high REAL NOT NULL,
                low REAL NOT NULL,
                close REAL NOT NULL,
                received_at TEXT NOT NULL,
                source TEXT NOT NULL,
                websocket_host TEXT NOT NULL,
                UNIQUE(symbol,timeframe_s,timestamp_s)
            )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_otc_history_time ON otc_history_candles(timeframe_s,timestamp_s)")
        con.execute("""
            CREATE TABLE IF NOT EXISTS otc_bridge_diagnostic (
                id INTEGER PRIMARY KEY CHECK(id=1),
                reported_at TEXT NOT NULL,
                hook_supported INTEGER NOT NULL,
                hook_installed INTEGER NOT NULL,
                websocket_seen INTEGER NOT NULL,
                websocket_connected INTEGER NOT NULL,
                authenticated INTEGER NOT NULL,
                websocket_host TEXT NOT NULL,
                stream_event_count INTEGER NOT NULL,
                text_frame_count INTEGER NOT NULL,
                binary_frame_count INTEGER NOT NULL,
                last_frame_at_ms INTEGER NOT NULL,
                diagnostic_detail TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS otc_feed_heartbeat (
                id INTEGER PRIMARY KEY CHECK(id=1),
                authenticated INTEGER NOT NULL,
                websocket_connected INTEGER NOT NULL,
                websocket_host TEXT NOT NULL,
                last_seen_at TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS market_feed_ticks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_mode TEXT NOT NULL CHECK(account_mode IN ('DEMO','LIVE')),
                symbol TEXT NOT NULL,
                timestamp_ms INTEGER NOT NULL,
                price REAL NOT NULL CHECK(price > 0),
                received_at TEXT NOT NULL,
                source TEXT NOT NULL,
                websocket_host TEXT NOT NULL,
                UNIQUE(account_mode,symbol,timestamp_ms,price)
            )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_market_ticks_feed_time ON market_feed_ticks(account_mode,symbol,timestamp_ms)")
        con.execute("""
            CREATE TABLE IF NOT EXISTS market_feed_candles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_mode TEXT NOT NULL CHECK(account_mode IN ('DEMO','LIVE')),
                symbol TEXT NOT NULL,
                timeframe_s INTEGER NOT NULL,
                timestamp_s INTEGER NOT NULL,
                open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
                received_at TEXT NOT NULL, source TEXT NOT NULL, websocket_host TEXT NOT NULL,
                UNIQUE(account_mode,symbol,timeframe_s,timestamp_s)
            )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_market_candles_feed_time ON market_feed_candles(account_mode,symbol,timeframe_s,timestamp_s)")
        con.execute("""
            CREATE TABLE IF NOT EXISTS market_feed_heartbeats (
                account_mode TEXT NOT NULL CHECK(account_mode IN ('DEMO','LIVE')),
                symbol TEXT NOT NULL,
                timeframe_s INTEGER NOT NULL DEFAULT 0,
                authenticated INTEGER NOT NULL,
                websocket_connected INTEGER NOT NULL,
                websocket_host TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                last_tick_at_ms INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(account_mode,symbol)
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS telegram_heartbeat (
                id INTEGER PRIMARY KEY CHECK(id=1),
                bot_username TEXT NOT NULL,
                last_seen_at TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS telegram_delivery_settings (
                id INTEGER PRIMARY KEY CHECK(id=1),
                predictions_enabled INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )
        """)
        con.execute("""
            INSERT OR IGNORE INTO telegram_delivery_settings(id,predictions_enabled,updated_at)
            VALUES(1,0,?)
        """, (datetime.now(timezone.utc).isoformat(),))
_init_db()

@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response

@app.on_event("startup")
def resume_workers_after_restart():
    resume = _adapter("phoenix3.pocket_option_runtime:resume_background_services")
    if resume:
        try:
            resume()
        except Exception:
            logging.getLogger("phoenix3.control_api").exception("Background worker resume failed")


@app.get("/health")
def health():
    return {"status": "ok", "service": "PHOENIX 3.0 PRO control gateway", "mode": "development", "feed": _feed_status()}

def record_prediction(symbol: str, direction: str, created_at: str,
                      expiry_at: str, entry_price: float | None,
                      confidence: float | None = None,
                      source: str = "Pocket Option EUR/USD OTC") -> int:
    """Persist one forecast from the verified prediction runtime."""
    if symbol != "EURUSD_otc" or direction not in {"BUY", "SELL", "WAIT", "NO SIGNAL"}:
        raise ValueError("Only EUR/USD OTC BUY/SELL/WAIT/NO SIGNAL forecasts may be journaled.")
    if source != "Pocket Option EUR/USD OTC":
        raise ValueError("Prediction source must be Pocket Option EUR/USD OTC.")
    with _db() as con:
        cur = con.execute(
            "INSERT OR IGNORE INTO predictions(created_at,symbol,direction,expiry_at,entry_price,confidence,source) VALUES(?,?,?,?,?,?,?)",
            (created_at, symbol, direction, expiry_at, float(entry_price) if entry_price is not None else None, confidence, source)
        )
        return int(cur.lastrowid)


_state: dict[str, Any] = {
    "signals": {"status": "STOPPED", "detail": "No signal worker started."},
    "training": {"status": "IDLE", "detail": "No OTC training job started.", "candidate": "Not available"},
    "activity": "Control API started; live services have not yet been verified.",
    "telegram_delivery_verified": False,
}

def require_read_access(
    authorization: str | None = Header(default=None),
    x_phoenix_telegram_key: str | None = Header(default=None),
) -> None:
    control_key = os.getenv("ENGINE30_CONTROL_TOKEN", "")
    telegram_key = os.getenv("PHOENIX_TELEGRAM_CLIENT_TOKEN", "")
    if not telegram_key and control_key:
        telegram_key = hmac.new(
            control_key.encode("utf-8"),
            b"phoenix3-telegram-client-v1",
            hashlib.sha256,
        ).hexdigest()
    bearer = authorization.removeprefix("Bearer ").strip() if authorization else ""
    if control_key and bearer and hmac.compare_digest(bearer, control_key):
        return
    if telegram_key and x_phoenix_telegram_key and hmac.compare_digest(x_phoenix_telegram_key, telegram_key):
        return
    raise HTTPException(status_code=401, detail="Read access key is missing or invalid.")


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat()

def require_control_token(authorization: str | None = Header(default=None)) -> None:
    expected = os.getenv("ENGINE30_CONTROL_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=503, detail="Control API is locked: set ENGINE30_CONTROL_TOKEN in the deployment environment.")
    if authorization != f"Bearer {expected}":
        raise HTTPException(status_code=401, detail="Dashboard access token is missing or invalid.")

@app.post("/api/feed/diagnostic")
async def ingest_feed_diagnostic(request: Request, x_feed_key: str | None = Header(default=None)):
    expected = os.getenv("ENGINE30_FEED_INGEST_TOKEN", "")
    if not expected:
        control_key = os.getenv("ENGINE30_CONTROL_TOKEN", "")
        if control_key:
            expected = hmac.new(control_key.encode("utf-8"), b"phoenix3-feed-ingest-v1", hashlib.sha256).hexdigest()
    if not expected or not x_feed_key or not hmac.compare_digest(x_feed_key, expected):
        raise HTTPException(status_code=401, detail="Feed relay key is missing or invalid.")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Diagnostic must be valid JSON.")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=422, detail="Diagnostic must be an object.")
    host = str(payload.get("websocketHost", ""))[:160].lower()
    supported_host = host == "po.market" or host.endswith(".po.market") or host == "pocketoption.com" or host.endswith(".pocketoption.com")
    values = (_utc(), int(payload.get("hookSupported") is True), int(payload.get("hookInstalled") is True),
        int(payload.get("websocketSeen") is True), int(payload.get("websocketConnected") is True),
        int(payload.get("authenticated") is True), host if supported_host else "REJECTED:" + host,
        max(0, min(int(payload.get("streamEventCount", 0) or 0), 2147483647)),
        max(0, min(int(payload.get("textFrameCount", 0) or 0), 2147483647)),
        max(0, min(int(payload.get("binaryFrameCount", 0) or 0), 2147483647)),
        max(0, min(int(payload.get("lastFrameAt", 0) or 0), 9223372036854775807)),
        str(payload.get("diagnosticDetail", ""))[:500])
    with _db() as con:
        con.execute("""INSERT INTO otc_bridge_diagnostic
            (id,reported_at,hook_supported,hook_installed,websocket_seen,websocket_connected,authenticated,
             websocket_host,stream_event_count,text_frame_count,binary_frame_count,last_frame_at_ms,diagnostic_detail)
            VALUES(1,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            reported_at=excluded.reported_at,hook_supported=excluded.hook_supported,hook_installed=excluded.hook_installed,
            websocket_seen=excluded.websocket_seen,websocket_connected=excluded.websocket_connected,
            authenticated=excluded.authenticated,websocket_host=excluded.websocket_host,
            stream_event_count=excluded.stream_event_count,text_frame_count=excluded.text_frame_count,
            binary_frame_count=excluded.binary_frame_count,last_frame_at_ms=excluded.last_frame_at_ms,
            diagnostic_detail=excluded.diagnostic_detail""", values)
    return {"ok": True, "diagnostic_received": True, "reported_at": values[0]}


@app.post("/api/feed/ingest")
async def ingest_feed(request: Request, x_feed_key: str | None = Header(default=None)):
    expected = os.getenv("ENGINE30_FEED_INGEST_TOKEN", "")
    if not expected:
        control_key = os.getenv("ENGINE30_CONTROL_TOKEN", "")
        if control_key:
            expected = hmac.new(control_key.encode("utf-8"), b"phoenix3-feed-ingest-v1", hashlib.sha256).hexdigest()
    if not expected or not x_feed_key or not hmac.compare_digest(x_feed_key, expected):
        raise HTTPException(status_code=401, detail="Feed relay key is missing or invalid.")
    content_length = request.headers.get("content-length")
    if content_length and int(content_length) > 524288:
        raise HTTPException(status_code=413, detail="Feed batch is too large.")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Feed batch must be valid JSON.")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Feed batch must be an object.")
    symbol = str(payload.get("symbol", "")).strip().upper()
    mode = str(payload.get("account_mode", "")).strip().upper()
    source = str(payload.get("source", "")).strip()
    host = str(payload.get("websocket_host", "")).strip().lower()
    if not __import__("re").fullmatch(r"[A-Z]{6}(_OTC)?", symbol) or mode not in {"DEMO", "LIVE"}:
        raise HTTPException(status_code=422, detail="A supported currency pair and explicitly verified DEMO/LIVE mode are required.")
    if source != f"Pocket Option {mode} {symbol}":
        raise HTTPException(status_code=422, detail="Feed source does not match the selected pair and account mode.")
    if not (host == "po.market" or host.endswith(".po.market") or host == "pocketoption.com" or host.endswith(".pocketoption.com")):
        raise HTTPException(status_code=422, detail="WebSocket host is not a verified Pocket Option domain.")
    if payload.get("authenticated") is not True or payload.get("websocket_connected") is not True:
        raise HTTPException(status_code=409, detail="An authenticated connected Pocket Option session is required.")
    timeframe = payload.get("timeframe_s")
    try:
        timeframe = int(timeframe)
    except (TypeError, ValueError):
        timeframe = 0
    allowed_periods = {60, 300, 900, 1800, 3600, 14400, 86400}
    if timeframe not in allowed_periods:
        raise HTTPException(status_code=422, detail="Selected chart timeframe is not verified.")
    history_batches = payload.get("history", [])
    ticks = payload.get("ticks")
    if not isinstance(history_batches, list) or len(history_batches) > 8:
        raise HTTPException(status_code=422, detail="History batch must contain at most 8 events.")
    if not isinstance(ticks, list) or len(ticks) > 100:
        raise HTTPException(status_code=422, detail="Tick batch must contain at most 100 ticks.")
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    accepted = accepted_history = 0
    last_tick_ms = 0
    with _db() as con:
        for batch in history_batches:
            if not isinstance(batch, dict) or str(batch.get("symbol", "")).upper() != symbol:
                continue
            try:
                period = int(batch.get("period"))
            except (TypeError, ValueError):
                continue
            if period not in allowed_periods:
                continue
            candles = batch.get("candles")
            if not isinstance(candles, list) or len(candles) > 1500:
                continue
            for candle in candles:
                if not isinstance(candle, dict):
                    continue
                try:
                    raw_ts = float(candle.get("timestamp"))
                    timestamp_s = int(raw_ts / 1000 if raw_ts > 1e12 else raw_ts)
                    o,h,l,cl = (float(candle[k]) for k in ("open","high","low","close"))
                except (TypeError, ValueError, KeyError, OverflowError):
                    continue
                vals = (o,h,l,cl)
                if not all(__import__("math").isfinite(v) and v > 0 for v in vals):
                    continue
                if timestamp_s < now_ms // 1000 - 90*86400 or timestamp_s > now_ms // 1000 + 300:
                    continue
                if h < max(o,cl,l) or l > min(o,cl,h):
                    continue
                cur = con.execute("""INSERT OR IGNORE INTO market_feed_candles
                    (account_mode,symbol,timeframe_s,timestamp_s,open,high,low,close,received_at,source,websocket_host)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (mode,symbol,period,timestamp_s,o,h,l,cl,_utc(),source,host))
                accepted_history += int(cur.rowcount > 0)
        for tick in ticks:
            if not isinstance(tick, dict) or str(tick.get("symbol", "")).upper() != symbol:
                continue
            try:
                raw_ts, price = float(tick.get("timestamp")), float(tick.get("price"))
                timestamp_ms = int(raw_ts if raw_ts > 1e12 else raw_ts*1000)
            except (TypeError, ValueError, OverflowError):
                continue
            if not __import__("math").isfinite(price) or price <= 0 or timestamp_ms < now_ms-30000 or timestamp_ms > now_ms+5000:
                continue
            cur = con.execute("""INSERT OR IGNORE INTO market_feed_ticks
                (account_mode,symbol,timestamp_ms,price,received_at,source,websocket_host)
                VALUES(?,?,?,?,?,?,?)""", (mode,symbol,timestamp_ms,price,_utc(),source,host))
            accepted += int(cur.rowcount > 0)
            last_tick_ms = max(last_tick_ms, timestamp_ms)
        if accepted == 0 and accepted_history == 0:
            raise HTTPException(status_code=409, detail="No fresh, valid, non-duplicate market data was accepted.")
        con.execute("""INSERT INTO market_feed_heartbeats
            (account_mode,symbol,timeframe_s,authenticated,websocket_connected,websocket_host,last_seen_at,last_tick_at_ms)
            VALUES(?,?,?,1,1,?,?,?) ON CONFLICT(account_mode,symbol) DO UPDATE SET
            timeframe_s=excluded.timeframe_s,authenticated=1,websocket_connected=1,
            websocket_host=excluded.websocket_host,last_seen_at=excluded.last_seen_at,
            last_tick_at_ms=MAX(market_feed_heartbeats.last_tick_at_ms,excluded.last_tick_at_ms)""",
            (mode,symbol,timeframe,host,_utc(),last_tick_ms))
    return {"ok": True, "accepted": accepted, "accepted_history": accepted_history,
            "symbol": symbol, "account_mode": mode, "timeframe_s": timeframe,
            "feed": _market_feed_status(mode, symbol)}


def _market_feed_status(mode: str, symbol: str) -> dict[str, Any]:
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    with _db() as con:
        row = con.execute("""SELECT h.*, (SELECT MAX(timestamp_ms) FROM market_feed_ticks t
            WHERE t.account_mode=h.account_mode AND t.symbol=h.symbol) AS latest_ms
            FROM market_feed_heartbeats h WHERE h.account_mode=? AND h.symbol=?""", (mode,symbol)).fetchone()
    if row is None or not row["latest_ms"]:
        return {"status":"NOT CONNECTED","account_mode":mode,"symbol":symbol,"timeframe_s":0,"detail":f"No accepted fresh {mode} {symbol} ticks yet."}
    age = now_ms-int(row["latest_ms"])
    try:
        heartbeat_age = (datetime.now(timezone.utc)-datetime.fromisoformat(row["last_seen_at"])).total_seconds()*1000
    except (TypeError,ValueError):
        return {"status":"STALE / OFFLINE","account_mode":mode,"symbol":symbol,"timeframe_s":int(row["timeframe_s"]),"detail":"Feed heartbeat timestamp is invalid."}
    if not row["authenticated"] or not row["websocket_connected"] or age < -5000 or age > 20000 or heartbeat_age > 30000:
        return {"status":"STALE / OFFLINE","account_mode":mode,"symbol":symbol,"timeframe_s":int(row["timeframe_s"]),"detail":f"{mode} {symbol} feed is not fresh and authenticated (tick age {age} ms)."}
    return {"status":"CONNECTED","account_mode":mode,"symbol":symbol,"timeframe_s":int(row["timeframe_s"]),"detail":f"Verified {mode} {symbol} feed accepted; latest tick {age} ms old."}

def _adapter(name: str):
    try:
        module_name, attr = name.rsplit(":", 1)
        module = __import__(module_name, fromlist=[attr])
        return getattr(module, attr)
    except (ImportError, AttributeError, ValueError):
        return None

def _feed_status() -> dict[str, str]:
    with _db() as con:
        try:
            latest_feed = con.execute("SELECT account_mode,symbol FROM market_feed_heartbeats ORDER BY last_seen_at DESC LIMIT 1").fetchone()
        except sqlite3.OperationalError:
            latest_feed = None
    if latest_feed is not None:
        return _market_feed_status(latest_feed["account_mode"], latest_feed["symbol"])
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    with _db() as con:
        heartbeat = con.execute(
            "SELECT authenticated,websocket_connected,websocket_host,last_seen_at FROM otc_feed_heartbeat WHERE id=1"
        ).fetchone()
        latest = con.execute(
            "SELECT MAX(timestamp_ms) AS latest_ms FROM otc_ticks WHERE symbol='EURUSD_otc'"
        ).fetchone()
    if heartbeat is None or latest is None or latest["latest_ms"] is None:
        with _db() as con:
            diagnostic = con.execute("SELECT * FROM otc_bridge_diagnostic WHERE id=1").fetchone()
        if diagnostic is None:
            return {"status": "NOT CONNECTED", "detail": "No bridge diagnostic or authenticated Pocket Option EUR/USD OTC data has reached the cloud relay."}
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(diagnostic["reported_at"])).total_seconds()
        if age > 60:
            return {"status": "BRIDGE OFFLINE", "detail": f"Last bridge diagnostic was {int(age)} seconds ago."}
        if not diagnostic["hook_supported"] or not diagnostic["hook_installed"]:
            return {"status": "BRIDGE HOOK ERROR", "detail": "Android WebView did not install the Pocket Option WebSocket capture hook."}
        if not diagnostic["websocket_seen"]:
            return {"status": "WAITING FOR POCKET OPTION", "detail": "Bridge is online, but no Pocket Option market WebSocket has been observed. Keep the logged-in DEMO EURUSD_otc chart open."}
        if not diagnostic["websocket_connected"]:
            return {"status": "WEBSOCKET DISCONNECTED", "detail": "Pocket Option WebSocket was observed but is currently disconnected."}
        if not diagnostic["authenticated"]:
            return {"status": "WAITING FOR AUTH", "detail": "Pocket Option WebSocket is connected but its success-auth confirmation has not been observed."}
        return {"status": "WAITING FOR OTC TICKS", "detail": f"Authenticated socket has no accepted EURUSD_otc ticks yet. Text frames: {diagnostic['text_frame_count']}; binary frames: {diagnostic['binary_frame_count']}; detail: {diagnostic['diagnostic_detail'] or 'No parser error recorded.'}"}
    try:
        last_seen_ms = int(datetime.fromisoformat(heartbeat["last_seen_at"]).timestamp() * 1000)
    except (TypeError, ValueError):
        return {"status": "STALE / OFFLINE", "detail": "Feed heartbeat timestamp is invalid."}
    tick_age = now_ms - int(latest["latest_ms"])
    heartbeat_age = now_ms - last_seen_ms
    if not bool(heartbeat["authenticated"]) or not bool(heartbeat["websocket_connected"]):
        return {"status": "STALE / OFFLINE", "detail": "Pocket Option session or WebSocket is not authenticated and connected."}
    if heartbeat["websocket_host"] != "demo-api-eu.po.market":
        return {"status": "REJECTED", "detail": "Only the allow-listed Pocket Option demo WebSocket host is accepted."}
    if tick_age < -5000 or tick_age > 20000 or heartbeat_age > 30000:
        return {"status": "STALE / OFFLINE", "detail": f"Latest OTC tick age is {tick_age} ms; a fresh heartbeat and tick are required."}
    return {"status": "CONNECTED", "detail": f"Authenticated Pocket Option EUR/USD OTC demo feed is fresh ({tick_age} ms old)."}

def _telegram_status() -> dict[str, str]:
    with _db() as con:
        row = con.execute("SELECT bot_username,last_seen_at FROM telegram_heartbeat WHERE id=1").fetchone()
    if row is None:
        return {"status": "NOT CONNECTED", "detail": "Telegram bot has not sent a canonical API heartbeat."}
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(row["last_seen_at"])).total_seconds()
    except (TypeError, ValueError):
        return {"status": "UNAVAILABLE", "detail": "Telegram heartbeat timestamp is invalid."}
    if age > 90 or age < -5:
        return {"status": "STALE", "detail": f"Last Telegram heartbeat was {int(age)} seconds ago."}
    return {"status": "CONNECTED", "detail": f"Telegram @{row['bot_username']} heartbeat fresh ({int(age)} seconds old)."}

@app.get("/api/status")
def status(_: None = Depends(require_read_access)):
    feed = _feed_status()
    with _lock:
        signals = dict(_state["signals"])
        training = dict(_state["training"])
        activity = _state["activity"]
    signal_status = _adapter("phoenix3.pocket_option_runtime:signal_status")
    if signal_status:
        try:
            signals = signal_status()
        except Exception:
            pass
    model_status_adapter = _adapter("phoenix3.pocket_option_runtime:model_status")
    model = model_status_adapter() if model_status_adapter else {"status": "UNAVAILABLE", "detail": "OTC model runtime is unavailable."}
    training_status = _adapter("phoenix3.pocket_option_runtime:training_status")
    if training_status:
        try:
            training = training_status()
        except Exception:
            pass
    signal_adapter = _adapter("phoenix3.pocket_option_runtime:start_signal_loop")
    stop_signal_adapter = _adapter("phoenix3.pocket_option_runtime:stop_signal_loop")
    train_adapter = _adapter("phoenix3.pocket_option_runtime:start_training_job")
    stop_train_adapter = _adapter("phoenix3.pocket_option_runtime:stop_training_job")
    # The currently validated champion is DEMO EURUSD OTC M15 only.
    # Never route LIVE or another pair into that model until a separately
    # trained and promoted matching model exists.
    feed_ready = (feed["status"] == "CONNECTED"
                  and feed.get("account_mode") == "DEMO"
                  and feed.get("symbol") == "EURUSD_OTC"
                  and feed.get("timeframe_s") == 900)
    return {
        "feed": feed,
        "prediction_route": {
            "status": "READY" if feed_ready and model.get("status") == "READY" else "BLOCKED",
            "detail": ("Matching validated DEMO EURUSD OTC model route available." if feed_ready and model.get("status") == "READY"
                       else "No validated model for this exact pair/account-mode/timeframe. Feed ingestion remains isolated; predictions are blocked until that model is trained and promoted."),
            "account_mode": feed.get("account_mode", "UNKNOWN"),
            "symbol": feed.get("symbol", "UNKNOWN"),
            "timeframe_s": feed.get("timeframe_s"),
        },
        "signals": signals,
        "training": training,
        "model": model,
        "telegram": _telegram_status(),
        "activity": activity,
        "notice": "Fail-closed safety: signals require a fresh authenticated Pocket Option OTC feed, a promoted OTC-only champion, and a live Telegram heartbeat. No alternate feed or broker execution is permitted.",
        "controls": {
            "start_signals": bool(feed_ready and signal_adapter and model["status"] == "READY" and _telegram_status()["status"] == "CONNECTED" and signals["status"] != "RUNNING"),
            "stop_signals": bool(stop_signal_adapter and signals["status"] == "RUNNING"),
            "start_training": bool(train_adapter and training["status"] not in ("RUNNING", "QUEUED", "TRAINING", "TRAINING FROM LIVE/ARCHIVED DATA", "TRAINING FROM STORED HISTORICAL DATA", "COLLECTING HISTORICAL OTC DATA", "ARCHIVE REVIEW ONLY", "PAUSED")),
            "stop_training": bool(stop_train_adapter and training["status"] in ("RUNNING", "QUEUED", "TRAINING", "COLLECTING OTC DATA", "PAUSED", "RETRYING")),
        },
    }

@app.post("/api/signals/start")
def start_signals(_: None = Depends(require_control_token)):
    feed = _feed_status()
    if feed["status"] != "CONNECTED":
        raise HTTPException(status_code=503, detail="Signals not started: Pocket Option EUR/USD OTC feed is not verified. No fallback data source will be used.")
    start = _adapter("phoenix3.pocket_option_runtime:start_signal_loop")
    if start is None:
        raise HTTPException(status_code=503, detail="Signals not started: the validated Pocket Option signal runtime is not installed.")
    if _telegram_status()["status"] != "CONNECTED":
        raise HTTPException(status_code=503, detail="Signals not started: Telegram delivery is not verified.")
    try:
        start()
        with _lock:
            _state["signals"] = {"status": "RUNNING", "detail": "Pocket Option OTC signal loop started."}
            _state["activity"] = f"Signal loop started at {_utc()}."
        return {"ok": True, "message": "Signal loop started."}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Signal start failed: {exc}")

@app.post("/api/signals/stop")
def stop_signals(_: None = Depends(require_control_token)):
    stop = _adapter("phoenix3.pocket_option_runtime:stop_signal_loop")
    if stop is None:
        raise HTTPException(status_code=503, detail="Signal stop adapter is not installed.")
    try:
        stop()
        with _lock:
            _state["signals"] = {"status": "STOPPED", "detail": "Signal loop stopped by user."}
            _state["activity"] = f"Signal loop stopped at {_utc()}."
        return {"ok": True, "message": "Signal loop stopped."}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Signal stop failed: {exc}")

@app.post("/api/training/start")
def start_training(_: None = Depends(require_control_token)):
    feed = _feed_status()
    start = _adapter("phoenix3.pocket_option_runtime:start_training_job")
    if start is None:
        raise HTTPException(status_code=503, detail="Training not started: the OTC-only candidate training and evaluation pipeline is not installed. Existing non-OTC training will not be used.")
    try:
        job = start()
        with _lock:
            _state["training"] = {"status": "QUEUED", "detail": "OTC candidate training requested.", "candidate": str(job or "Queued")}
            _state["activity"] = f"OTC training requested at {_utc()}."
        return {"ok": True, "message": "OTC learning worker queued; it will use verified stored OTC history when the live feed is unavailable."}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Training start failed: {exc}")

@app.post("/api/training/stop")
def stop_training(_: None = Depends(require_control_token)):
    stop = _adapter("phoenix3.pocket_option_runtime:stop_training_job")
    if stop is None:
        raise HTTPException(status_code=503, detail="Training stop adapter is not installed.")
    try:
        stop()
        with _lock:
            _state["training"] = {"status": "STOPPED", "detail": "Training stopped by user.", "candidate": "Not promoted"}
            _state["activity"] = f"OTC training stopped at {_utc()}."
        return {"ok": True, "message": "Training stopped."}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Training stop failed: {exc}")

@app.get("/")
def dashboard():
    return FileResponse(WEB / "index.html")

@app.get("/api/predictions")
def predictions(_: None = Depends(require_read_access)):
    with _db() as con:
        rows = con.execute("SELECT * FROM predictions ORDER BY created_at DESC LIMIT 100").fetchall()
    return {"items": [dict(row) for row in rows]}

def record_prediction_id_update(prediction_id: int, outcome: str, exit_price: float, detail: str = "", entry_price: float | None = None):
    if outcome not in {"PASS", "FAIL", "DRAW"}:
        raise ValueError("Outcome must be PASS, FAIL or DRAW.")
    with _db() as con:
        con.execute("UPDATE predictions SET outcome=?, entry_price=COALESCE(?,entry_price), exit_price=?, result_detail=? WHERE id=? AND outcome='PENDING'",
                    (outcome, float(entry_price) if entry_price is not None else None, float(exit_price), detail, int(prediction_id)))

@app.post("/api/predictions/resolve")
def resolve_predictions(_: None = Depends(require_control_token)):
    resolver = _adapter("phoenix3.pocket_option_runtime:resolve_expired_predictions")
    if resolver is None:
        raise HTTPException(status_code=503, detail="Outcome checker is not installed; predictions remain pending rather than being guessed.")
    try:
        result = resolver(record_prediction_id_update)
        return {"ok": True, "resolved": int(result or 0)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Outcome resolution failed: {exc}")

@app.post("/api/learning/analyze")
def analyze_day(_: None = Depends(require_control_token)):
    learner = _adapter("phoenix3.pocket_option_runtime:analyze_daily_results")
    if learner is None:
        raise HTTPException(status_code=503, detail="Daily learning engine is not installed. No automatic parameter changes will be made.")
    with _db() as con:
        rows = [dict(row) for row in con.execute(
            "SELECT * FROM predictions WHERE date(created_at)=date('now') ORDER BY created_at"
        ).fetchall()]
    if not rows:
        raise HTTPException(status_code=409, detail="No predictions recorded today.")
    try:
        result = learner(rows)
        with _lock:
            _state["activity"] = f"Daily review completed at {_utc()}."
        return {"ok": True, "report": result}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Daily analysis failed: {exc}")


@app.post("/api/telegram/heartbeat")
async def telegram_heartbeat(request: Request, _: None = Depends(require_read_access)):
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Telegram heartbeat must be valid JSON.")
    username = str(payload.get("bot_username", "")).strip().lstrip("@")
    if not username or len(username) > 64:
        raise HTTPException(status_code=422, detail="Telegram bot username is invalid.")
    with _db() as con:
        con.execute("""INSERT INTO telegram_heartbeat(id,bot_username,last_seen_at)
            VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET
            bot_username=excluded.bot_username,last_seen_at=excluded.last_seen_at""",
            (username, _utc()))
    return {"ok": True, "telegram": _telegram_status()}

@app.get("/api/telegram/notifications")
def get_telegram_notifications(_: None = Depends(require_read_access)):
    with _db() as con:
        row = con.execute(
            "SELECT predictions_enabled,updated_at FROM telegram_delivery_settings WHERE id=1"
        ).fetchone()
    enabled = bool(row["predictions_enabled"]) if row else False
    signal_status_adapter = _adapter("phoenix3.pocket_option_runtime:signal_status")
    signals = signal_status_adapter() if signal_status_adapter else {"status": "UNAVAILABLE", "detail": "Prediction runtime unavailable."}
    return {"ok": True, "predictions_enabled": enabled, "signals": signals,
            "updated_at": row["updated_at"] if row else None}


def _apply_prediction_switch(enabled: bool):
    """One canonical switch controls paper signal selection and Telegram delivery."""
    start = _adapter("phoenix3.pocket_option_runtime:start_signal_loop")
    stop = _adapter("phoenix3.pocket_option_runtime:stop_signal_loop")
    status = _adapter("phoenix3.pocket_option_runtime:signal_status")
    if enabled:
        if start is None:
            raise HTTPException(status_code=503, detail="Prediction runtime is unavailable; switch was not changed.")
        try:
            start()
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Prediction worker could not start ({type(exc).__name__}); switch was not changed.")
    else:
        if stop is not None:
            try:
                stop()
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"Prediction worker could not stop ({type(exc).__name__}); switch was not changed.")
    with _db() as con:
        con.execute("""INSERT INTO telegram_delivery_settings(id,predictions_enabled,updated_at)
            VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET
            predictions_enabled=excluded.predictions_enabled,updated_at=excluded.updated_at""",
            (1 if enabled else 0, _utc()))
    signals = status() if status else {"status": "UNAVAILABLE", "detail": "Prediction runtime unavailable."}
    with _lock:
        _state["activity"] = (
            "Master prediction switch ON; canonical signal selection enabled. Research continues independently."
            if enabled else
            "Master prediction switch OFF; new paper signals and Telegram alerts paused. Background research continues."
        )
    return {"ok": True, "predictions_enabled": enabled, "signals": signals,
            "message": ("Canonical signal selection and Telegram delivery enabled. "
                        "The worker will wait safely for a fresh authenticated feed and validated model."
                        if enabled else
                        "New signal selection and Telegram delivery paused; background research remains enabled.")}


def _require_telegram_client(x_phoenix_telegram_key: str | None):
    control_key = os.getenv("ENGINE30_CONTROL_TOKEN", "")
    expected = os.getenv("PHOENIX_TELEGRAM_CLIENT_TOKEN", "")
    if not expected and control_key:
        expected = hmac.new(control_key.encode("utf-8"), b"phoenix3-telegram-client-v1", hashlib.sha256).hexdigest()
    if not expected or not x_phoenix_telegram_key or not hmac.compare_digest(x_phoenix_telegram_key, expected):
        raise HTTPException(status_code=401, detail="Telegram client access key is missing or invalid.")


@app.post("/api/telegram/notifications")
async def set_telegram_notifications(request: Request, _: None = Depends(require_control_token)):
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Prediction switch setting must be valid JSON.")
    if not isinstance(payload, dict) or not isinstance(payload.get("enabled"), bool):
        raise HTTPException(status_code=422, detail="A boolean enabled value is required.")
    return _apply_prediction_switch(payload["enabled"])


@app.post("/api/telegram/predictions-switch")
async def set_telegram_predictions_switch(request: Request, x_phoenix_telegram_key: str | None = Header(default=None)):
    _require_telegram_client(x_phoenix_telegram_key)
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Prediction switch setting must be valid JSON.")
    if not isinstance(payload, dict) or not isinstance(payload.get("enabled"), bool):
        raise HTTPException(status_code=422, detail="A boolean enabled value is required.")
    return _apply_prediction_switch(payload["enabled"])


@app.post("/api/telegram/verify")
def verify_telegram(_: None = Depends(require_control_token)):
    status = _telegram_status()
    if status["status"] != "CONNECTED":
        raise HTTPException(status_code=503, detail=status["detail"])
    with _lock:
        _state["telegram_delivery_verified"] = True
        _state["activity"] = f"Telegram heartbeat verified at {_utc()}."
    return {"ok": True, "telegram": status}

@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(WEB / "manifest.webmanifest", media_type="application/manifest+json")

@app.get("/service-worker.js")
def service_worker():
    return FileResponse(WEB / "service-worker.js", media_type="application/javascript")


# Mobile control extensions: independent Telegram, diagnostics and message inbox.
from feature_api import router as feature_router
app.include_router(feature_router)

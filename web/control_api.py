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
import json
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
            CREATE TABLE IF NOT EXISTS market_ticks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                market_mode TEXT NOT NULL CHECK(market_mode IN ('DEMO','LIVE')),
                timestamp_ms INTEGER NOT NULL,
                price REAL NOT NULL,
                received_at TEXT NOT NULL,
                source TEXT NOT NULL,
                websocket_host TEXT NOT NULL,
                UNIQUE(symbol,market_mode,timestamp_ms,price)
            )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_market_ticks_lookup ON market_ticks(market_mode,symbol,timestamp_ms)")
        con.execute("""
            CREATE TABLE IF NOT EXISTS market_history_candles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                symbol TEXT NOT NULL,
                market_mode TEXT NOT NULL CHECK(market_mode IN ('DEMO','LIVE')),
                timeframe_s INTEGER NOT NULL,
                timestamp_s INTEGER NOT NULL,
                open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
                received_at TEXT NOT NULL, source TEXT NOT NULL, websocket_host TEXT NOT NULL,
                UNIQUE(symbol,market_mode,timeframe_s,timestamp_s)
            )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_market_history_lookup ON market_history_candles(market_mode,symbol,timeframe_s,timestamp_s)")
        con.execute("""
            CREATE TABLE IF NOT EXISTS market_feed_heartbeat (
                market_mode TEXT PRIMARY KEY,
                authenticated INTEGER NOT NULL,
                websocket_connected INTEGER NOT NULL,
                websocket_host TEXT NOT NULL,
                last_seen_at TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS market_feed_heartbeats (
                market_mode TEXT NOT NULL CHECK(market_mode IN ('DEMO','LIVE')),
                symbol TEXT NOT NULL,
                timeframe_s INTEGER NOT NULL DEFAULT 0,
                authenticated INTEGER NOT NULL,
                websocket_connected INTEGER NOT NULL,
                websocket_host TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                last_tick_at_ms INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(market_mode,symbol)
            )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_market_feed_heartbeats_seen ON market_feed_heartbeats(last_seen_at)")

        con.execute("""
            CREATE TABLE IF NOT EXISTS market_bridge_diagnostics (
                market_mode TEXT NOT NULL,
                symbol TEXT NOT NULL,
                timeframe_s INTEGER NOT NULL DEFAULT 0,
                reported_at TEXT NOT NULL,
                websocket_host TEXT NOT NULL DEFAULT '',
                payload_json TEXT NOT NULL,
                PRIMARY KEY(market_mode,symbol)
            )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_market_bridge_diagnostics_reported ON market_bridge_diagnostics(reported_at)")
        con.execute("""
            CREATE TABLE IF NOT EXISTS market_feed_selection (
                id INTEGER PRIMARY KEY CHECK(id=1),
                market_mode TEXT NOT NULL CHECK(market_mode IN ('DEMO','LIVE')),
                symbol TEXT NOT NULL,
                timeframe_s INTEGER NOT NULL,
                websocket_host TEXT NOT NULL,
                reported_at TEXT NOT NULL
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


@app.post("/api/feed/bridge-diagnostic")
async def ingest_bridge_diagnostic(request: Request, x_feed_key: str | None = Header(default=None)):
    """Store safe Pocket Bridge telemetry; this endpoint never marks a market feed connected."""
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
        raise HTTPException(status_code=400, detail="Bridge diagnostic must be valid JSON.")
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Bridge diagnostic must be an object.")
    import re
    host = str(payload.get("websocketHost", ""))[:160].lower()
    if host and not re.fullmatch(r"(?:demo-)?api-[a-z0-9-]+\\.po\\.market", host):
        raise HTTPException(status_code=422, detail="WebSocket host is not an approved Pocket Option market host.")
    inferred_mode = ("DEMO" if host.startswith("demo-") else "LIVE") if host else "UNKNOWN"
    mode = str(payload.get("marketMode", "UNKNOWN")).upper()
    if mode != inferred_mode:
        raise HTTPException(status_code=422, detail="Reported account mode does not match the observed Pocket Option socket host.")
    symbol = str(payload.get("latestSymbol", "")).upper()
    if not re.fullmatch(r"[A-Z]{6}(?:_OTC)?", symbol):
        symbol = "UNKNOWN"
    try:
        timeframe = int(payload.get("selectedTimeframeSeconds", 0) or 0)
        if timeframe not in {0,60,300,900,1800,3600,14400,86400}:
            timeframe = 0
    except (TypeError, ValueError):
        timeframe = 0
    safe = {}
    bool_fields = ("hookSupported","hookInstalled","websocketSeen","websocketConnected","authenticated")
    int_fields = ("streamEventCount","textFrameCount","binaryFrameCount","lastFrameAt",
                  "parsedPriceTickCount","rejectedStreamCount","outboundFrameCount")
    str_fields = ("lastParserEvent","lastParserNamespace","lastOutboundEvent","lastStreamShape","lastRelayResult")
    for key in bool_fields:
        safe[key] = payload.get(key) is True
    for key in int_fields:
        try:
            safe[key] = max(0, min(int(payload.get(key, 0) or 0), 9223372036854775807))
        except (TypeError, ValueError, OverflowError):
            safe[key] = 0
    for key in str_fields:
        safe[key] = str(payload.get(key, ""))[:240]
    # Intentionally omit all raw frames, cookies, authorization headers and account data.
    reported_at = _utc()
    with _db() as con:
        con.execute("""INSERT INTO market_bridge_diagnostics
            (market_mode,symbol,timeframe_s,reported_at,websocket_host,payload_json)
            VALUES(?,?,?,?,?,?) ON CONFLICT(market_mode,symbol) DO UPDATE SET
            timeframe_s=excluded.timeframe_s,reported_at=excluded.reported_at,
            websocket_host=excluded.websocket_host,payload_json=excluded.payload_json""",
            (mode,symbol,timeframe,reported_at,host,json.dumps(safe,separators=(",",":"))))
    return {"ok": True, "diagnostic_received": True, "market_mode": mode,
            "symbol": symbol, "reported_at": reported_at, "feed_state_unchanged": True}


@app.get("/api/market/bridge-diagnostics")
def get_bridge_diagnostics(_: None = Depends(require_read_access)):
    with _db() as con:
        rows = con.execute("""SELECT market_mode,symbol,timeframe_s,reported_at,
            websocket_host,payload_json FROM market_bridge_diagnostics
            ORDER BY reported_at DESC LIMIT 20""").fetchall()
    items = []
    for row in rows:
        try:
            payload = json.loads(row["payload_json"])
        except Exception:
            payload = {}
        items.append({"market_mode":row["market_mode"],"symbol":row["symbol"],
            "timeframe_s":row["timeframe_s"],"reported_at":row["reported_at"],
            "websocket_host":row["websocket_host"],"diagnostics":payload})
    return {"items":items,"count":len(items)}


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
    if not isinstance(payload, dict) or payload.get("symbol") != "EURUSD_otc":
        raise HTTPException(status_code=422, detail="Only EUR/USD OTC bridge diagnostics are accepted.")
    host = str(payload.get("websocketHost", ""))[:160]
    if host and host != "demo-api-eu.po.market":
        host = "REJECTED:" + host
    def flag(key):
        return 1 if payload.get(key) is True else 0
    values = (
        _utc(), flag("hookSupported"), flag("hookInstalled"), flag("websocketSeen"),
        flag("websocketConnected"), flag("authenticated"), host,
        max(0, min(int(payload.get("streamEventCount", 0) or 0), 2147483647)),
        max(0, min(int(payload.get("textFrameCount", 0) or 0), 2147483647)),
        max(0, min(int(payload.get("binaryFrameCount", 0) or 0), 2147483647)),
        max(0, min(int(payload.get("lastFrameAt", 0) or 0), 9223372036854775807)),
        str(payload.get("diagnosticDetail", ""))[:500],
    )
    with _db() as con:
        con.execute("""INSERT INTO otc_bridge_diagnostic
            (id,reported_at,hook_supported,hook_installed,websocket_seen,websocket_connected,
             authenticated,websocket_host,stream_event_count,text_frame_count,binary_frame_count,
             last_frame_at_ms,diagnostic_detail)
            VALUES(1,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET reported_at=excluded.reported_at,
             hook_supported=excluded.hook_supported,hook_installed=excluded.hook_installed,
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
            expected = hmac.new(
                control_key.encode("utf-8"),
                b"phoenix3-feed-ingest-v1",
                hashlib.sha256,
            ).hexdigest()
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
    if payload.get("symbol") != "EURUSD_otc" or payload.get("source") != "Pocket Option EUR/USD OTC":
        raise HTTPException(status_code=422, detail="Only Pocket Option EUR/USD OTC data is accepted.")
    host = str(payload.get("websocket_host", ""))
    if host != "demo-api-eu.po.market":
        raise HTTPException(status_code=422, detail="WebSocket host is not on the Pocket Option demo allow-list.")
    if payload.get("authenticated") is not True or payload.get("websocket_connected") is not True:
        raise HTTPException(status_code=409, detail="The bridge must confirm an authenticated connected Pocket Option session.")
    history_batches = payload.get("history", [])
    if not isinstance(history_batches, list) or len(history_batches) > 8:
        raise HTTPException(status_code=422, detail="History batch must contain at most 8 chart-history events.")
    ticks = payload.get("ticks")
    if not isinstance(ticks, list) or len(ticks) > 100:
        raise HTTPException(status_code=422, detail="A batch may contain between 0 and 100 ticks; an empty batch is a heartbeat.")
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    accepted = 0
    accepted_history = 0
    with _db() as con:
        for batch in history_batches:
            if not isinstance(batch, dict) or batch.get("symbol") != "EURUSD_otc":
                continue
            try:
                period = int(batch.get("period"))
            except (TypeError, ValueError):
                continue
            if period not in {60, 900}:
                continue
            candles = batch.get("candles")
            if not isinstance(candles, list) or len(candles) > 1500:
                continue
            for candle in candles:
                if not isinstance(candle, dict):
                    continue
                try:
                    raw_ts = float(candle.get("timestamp"))
                    timestamp_s = int(raw_ts / 1000.0 if raw_ts > 1e12 else raw_ts)
                    open_price = float(candle.get("open"))
                    high_price = float(candle.get("high"))
                    low_price = float(candle.get("low"))
                    close_price = float(candle.get("close"))
                except (TypeError, ValueError, OverflowError):
                    continue
                if timestamp_s < int(now_ms / 1000) - 90 * 86400 or timestamp_s > int(now_ms / 1000) + 300:
                    continue
                values = (open_price, high_price, low_price, close_price)
                if not all(0.5 <= value <= 2.0 for value in values):
                    continue
                if high_price < max(open_price, close_price, low_price) or low_price > min(open_price, close_price, high_price):
                    continue
                cur = con.execute(
                    """INSERT OR IGNORE INTO otc_history_candles
                    (symbol,timeframe_s,timestamp_s,open,high,low,close,received_at,source,websocket_host)
                    VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    ("EURUSD_otc", period, timestamp_s, open_price, high_price, low_price, close_price,
                     _utc(), "Pocket Option EUR/USD OTC", host),
                )
                accepted_history += int(cur.rowcount > 0)
        for tick in ticks:
            if not isinstance(tick, dict):
                continue
            try:
                timestamp = float(tick.get("timestamp"))
                timestamp_ms = int(timestamp if timestamp > 1e12 else timestamp * 1000)
                price = float(tick.get("price"))
            except (TypeError, ValueError, OverflowError):
                continue
            if not (0.5 <= price <= 2.0) or abs(now_ms - timestamp_ms) > 30000:
                continue
            cur = con.execute(
                """INSERT OR IGNORE INTO otc_ticks
                (symbol,timestamp_ms,price,received_at,source,websocket_host)
                VALUES(?,?,?,?,?,?)""",
                ("EURUSD_otc", timestamp_ms, price, _utc(),
                 "Pocket Option EUR/USD OTC", host),
            )
            accepted += int(cur.rowcount > 0)
        con.execute(
            """INSERT INTO otc_feed_heartbeat
            (id,authenticated,websocket_connected,websocket_host,last_seen_at)
            VALUES(1,1,1,?,?)
            ON CONFLICT(id) DO UPDATE SET authenticated=1,websocket_connected=1,
            websocket_host=excluded.websocket_host,last_seen_at=excluded.last_seen_at""",
            (host, _utc()),
        )
    return {"ok": True, "accepted": accepted, "accepted_history": accepted_history, "feed": _feed_status()}


@app.post("/api/feed/market-ingest")
async def ingest_market_feed(request: Request, x_feed_key: str | None = Header(default=None)):
    """Store verified Pocket Option DEMO/LIVE data in separate pair and timeframe partitions."""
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
    import re, math
    host = str(payload.get("websocket_host", "")).lower()
    if not re.fullmatch(r"(?:demo-)?api-[a-z0-9-]+\.po\.market", host):
        raise HTTPException(status_code=422, detail="WebSocket host is not an approved Pocket Option market host.")
    inferred_mode = "DEMO" if host.startswith("demo-") else "LIVE"
    mode = str(payload.get("market_mode", "")).upper()
    if mode != inferred_mode:
        raise HTTPException(status_code=422, detail="Market mode does not match the authenticated Pocket Option socket host.")
    if payload.get("authenticated") is not True or payload.get("websocket_connected") is not True:
        raise HTTPException(status_code=409, detail="A success-authenticated connected Pocket Option market socket is required.")
    raw_timeframe = payload.get("timeframe_s")
    try:
        selected_period = int(raw_timeframe) if raw_timeframe is not None else 0
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="The selected candle timeframe is invalid.")
    allowed_periods = {60,300,900,1800,3600,14400,86400}
    if raw_timeframe is not None and selected_period not in allowed_periods:
        raise HTTPException(status_code=422, detail="The selected candle timeframe is not verified.")
    history_batches, ticks = payload.get("history", []), payload.get("ticks")
    selected_symbol = str(payload.get("selected_symbol", "")).upper()
    if not re.fullmatch(r"[A-Z]{6}(?:_OTC)?", selected_symbol):
        candidates = {str(item.get("symbol","")).upper() for item in (ticks if isinstance(ticks,list) else []) if isinstance(item,dict)}
        candidates.update(str(item.get("symbol","")).upper() for item in (history_batches if isinstance(history_batches,list) else []) if isinstance(item,dict))
        candidates = {item for item in candidates if re.fullmatch(r"[A-Z]{6}(?:_OTC)?",item)}
        if len(candidates)==1:
            selected_symbol=next(iter(candidates))
        else:
            raise HTTPException(status_code=422, detail="The currently selected Pocket Option pair has not been identified.")
    if selected_period not in allowed_periods:
        history_periods=set()
        if isinstance(history_batches,list):
            for item in history_batches:
                if isinstance(item,dict):
                    try: history_periods.add(int(item.get("period")))
                    except (TypeError,ValueError): pass
        selected_period=next(iter(history_periods)) if len(history_periods)==1 else 0
    if selected_period not in allowed_periods and selected_period != 0:
        raise HTTPException(status_code=422, detail="The selected candle timeframe is not verified; timeframe remains UNKNOWN until the Bridge observes it.")
    if not isinstance(history_batches, list) or len(history_batches) > 8:
        raise HTTPException(status_code=422, detail="History batch must contain at most 8 candle events.")
    if not isinstance(ticks, list) or len(ticks) > 100:
        raise HTTPException(status_code=422, detail="Tick batch must contain at most 100 ticks.")
    symbol_re = re.compile(r"^[A-Z]{6}(?:_OTC)?$", re.I)
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    accepted = accepted_history = 0
    accepted_symbols: dict[str,int] = {}
    with _db() as con:
        con.execute("""INSERT INTO market_feed_selection
            (id,market_mode,symbol,timeframe_s,websocket_host,reported_at)
            VALUES(1,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
            market_mode=excluded.market_mode,symbol=excluded.symbol,timeframe_s=excluded.timeframe_s,
            websocket_host=excluded.websocket_host,reported_at=excluded.reported_at""",
            (mode,selected_symbol,selected_period,host,_utc()))
        for batch in history_batches:
            if not isinstance(batch, dict):
                continue
            symbol = str(batch.get("symbol", "")).upper()
            if not symbol_re.fullmatch(symbol):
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
                    timestamp_s = int(raw_ts/1000 if raw_ts > 1e12 else raw_ts)
                    op,hi,lo,cl = (float(candle[k]) for k in ("open","high","low","close"))
                except (TypeError,ValueError,KeyError,OverflowError):
                    continue
                if not all(math.isfinite(v) and v > 0 for v in (op,hi,lo,cl)):
                    continue
                if timestamp_s < now_ms//1000-90*86400 or timestamp_s > now_ms//1000+300:
                    continue
                if hi < max(op,cl,lo) or lo > min(op,cl,hi):
                    continue
                cur=con.execute("""INSERT OR IGNORE INTO market_history_candles
                    (symbol,market_mode,timeframe_s,timestamp_s,open,high,low,close,received_at,source,websocket_host)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (symbol,mode,period,timestamp_s,op,hi,lo,cl,_utc(),"Pocket Option "+mode,host))
                accepted_history += int(cur.rowcount>0)
                if mode=="DEMO" and host=="demo-api-eu.po.market" and symbol=="EURUSD_OTC" and all(.5<=v<=2 for v in (op,hi,lo,cl)):
                    con.execute("""INSERT OR IGNORE INTO otc_history_candles
                        (symbol,timeframe_s,timestamp_s,open,high,low,close,received_at,source,websocket_host)
                        VALUES(?,?,?,?,?,?,?,?,?,?)""",
                        ("EURUSD_otc",period,timestamp_s,op,hi,lo,cl,_utc(),"Pocket Option EUR/USD OTC",host))
        for tick in ticks:
            if not isinstance(tick, dict):
                continue
            symbol=str(tick.get("symbol","")).upper()
            if not symbol_re.fullmatch(symbol):
                continue
            try:
                raw_ts,price=float(tick.get("timestamp")),float(tick.get("price"))
                timestamp_ms=int(raw_ts if raw_ts>1e12 else raw_ts*1000)
            except (TypeError,ValueError,OverflowError):
                continue
            if not math.isfinite(price) or price<=0 or timestamp_ms<now_ms-30000 or timestamp_ms>now_ms+5000:
                continue
            cur=con.execute("""INSERT OR IGNORE INTO market_ticks
                (symbol,market_mode,timestamp_ms,price,received_at,source,websocket_host)
                VALUES(?,?,?,?,?,?,?)""",
                (symbol,mode,timestamp_ms,price,_utc(),"Pocket Option "+mode,host))
            accepted += int(cur.rowcount>0)
            if cur.rowcount>0:
                accepted_symbols[symbol]=max(timestamp_ms,accepted_symbols.get(symbol,0))
            if mode=="DEMO" and host=="demo-api-eu.po.market" and symbol=="EURUSD_OTC" and .5<=price<=2:
                con.execute("""INSERT OR IGNORE INTO otc_ticks
                    (symbol,timestamp_ms,price,received_at,source,websocket_host)
                    VALUES(?,?,?,?,?,?)""",
                    ("EURUSD_otc",timestamp_ms,price,_utc(),"Pocket Option EUR/USD OTC",host))
        for symbol,last_tick_ms in accepted_symbols.items():
            con.execute("""INSERT INTO market_feed_heartbeats
                (market_mode,symbol,timeframe_s,authenticated,websocket_connected,websocket_host,last_seen_at,last_tick_at_ms)
                VALUES(?,?,?,1,1,?,?,?) ON CONFLICT(market_mode,symbol) DO UPDATE SET
                timeframe_s=excluded.timeframe_s,authenticated=1,websocket_connected=1,
                websocket_host=excluded.websocket_host,last_seen_at=excluded.last_seen_at,
                last_tick_at_ms=MAX(market_feed_heartbeats.last_tick_at_ms,excluded.last_tick_at_ms)""",
                (mode,symbol,selected_period,host,_utc(),last_tick_ms))
        con.execute("""INSERT INTO market_feed_heartbeat
            (market_mode,authenticated,websocket_connected,websocket_host,last_seen_at)
            VALUES(?,1,1,?,?) ON CONFLICT(market_mode) DO UPDATE SET
            authenticated=1,websocket_connected=1,websocket_host=excluded.websocket_host,last_seen_at=excluded.last_seen_at""",
            (mode,host,_utc()))
        if mode=="DEMO" and host=="demo-api-eu.po.market":
            con.execute("""INSERT INTO otc_feed_heartbeat
                (id,authenticated,websocket_connected,websocket_host,last_seen_at)
                VALUES(1,1,1,?,?) ON CONFLICT(id) DO UPDATE SET
                authenticated=1,websocket_connected=1,websocket_host=excluded.websocket_host,last_seen_at=excluded.last_seen_at""",
                (host,_utc()))
    feed_statuses=[_market_feed_status(mode,symbol) for symbol in accepted_symbols]
    selected_status=_market_feed_status(mode,selected_symbol)
    return {"ok":True,"market_mode":mode,"selected_symbol":selected_symbol,
            "websocket_host":host,"accepted":accepted,"accepted_history":accepted_history,
            "selected_feed":selected_status,"feeds":feed_statuses,
            "detail":"Market data is stored in isolated account-mode and symbol partitions; prediction routing requires an exact validated model."}


def _market_feed_status(mode: str, symbol: str) -> dict[str, Any]:
    now_ms=int(datetime.now(timezone.utc).timestamp()*1000)
    with _db() as con:
        row=con.execute("""SELECT h.*,
            (SELECT MAX(timestamp_ms) FROM market_ticks t WHERE t.market_mode=h.market_mode AND t.symbol=h.symbol) AS latest_ms,
            (SELECT COUNT(*) FROM market_ticks t WHERE t.market_mode=h.market_mode AND t.symbol=h.symbol) AS tick_count,
            (SELECT COUNT(*) FROM market_history_candles c WHERE c.market_mode=h.market_mode AND c.symbol=h.symbol) AS candle_count
            FROM market_feed_heartbeats h WHERE h.market_mode=? AND h.symbol=?""",(mode,symbol)).fetchone()
    if row is None or row["latest_ms"] is None:
        return {"status":"NOT CONNECTED","market_mode":mode,"symbol":symbol,"timeframe_s":0,"tick_count":0,"candle_count":0,
                "detail":f"No accepted {mode} {symbol} ticks have reached the cloud."}
    age=now_ms-int(row["latest_ms"])
    try:
        heartbeat_age=(datetime.now(timezone.utc)-datetime.fromisoformat(row["last_seen_at"])).total_seconds()*1000
    except (TypeError,ValueError):
        return {"status":"STALE / OFFLINE","market_mode":mode,"symbol":symbol,
                "timeframe_s":int(row["timeframe_s"]),"tick_count":int(row["tick_count"]),"candle_count":int(row["candle_count"]),"detail":"Feed heartbeat timestamp is invalid."}
    if not row["authenticated"] or not row["websocket_connected"] or age < -5000 or age > 20000 or heartbeat_age>30000:
        return {"status":"STALE / OFFLINE","market_mode":mode,"symbol":symbol,
                "timeframe_s":int(row["timeframe_s"]),"tick_count":int(row["tick_count"]),"candle_count":int(row["candle_count"]),"detail":f"{mode} {symbol} feed is stale or unauthenticated ({age} ms)."}
    return {"status":"CONNECTED","market_mode":mode,"symbol":symbol,
            "timeframe_s":int(row["timeframe_s"]),"tick_count":int(row["tick_count"]),"candle_count":int(row["candle_count"]),
            "detail":f"Verified {mode} {symbol} feed accepted; latest tick {age} ms old."}


@app.get("/api/market/feed-status")
def market_feed_status(_: None = Depends(require_read_access)):
    with _db() as con:
        try:
            rows=con.execute("SELECT market_mode,symbol FROM market_feed_heartbeats ORDER BY last_seen_at DESC").fetchall()
        except sqlite3.OperationalError:
            rows=[]
    feeds=[_market_feed_status(row["market_mode"],row["symbol"]) for row in rows]
    with _db() as con:
        try:
            selected=con.execute("SELECT market_mode,symbol FROM market_feed_selection WHERE id=1").fetchone()
        except sqlite3.OperationalError:
            selected=None
    selected_status=_market_feed_status(selected["market_mode"],selected["symbol"]) if selected else None
    return {"selected_feed":selected_status,"feeds":feeds,
            "forecasting_status":"Predictions require a validated model matching exact account mode, pair and timeframe."}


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
            selected = con.execute("SELECT market_mode,symbol FROM market_feed_selection WHERE id=1").fetchone()
        except sqlite3.OperationalError:
            selected = None
    if selected is not None:
        return _market_feed_status(selected["market_mode"], selected["symbol"])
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
    # Existing promoted champion is DEMO EURUSD OTC M15 only.
    feed_ready = (feed["status"] == "CONNECTED"
                  and feed.get("market_mode") == "DEMO"
                  and feed.get("symbol") == "EURUSD_OTC"
                  and feed.get("timeframe_s") == 900)
    return {
        "feed": feed,
        "prediction_route": {
            "status": "READY" if feed_ready and model.get("status") == "READY" else "BLOCKED",
            "market_mode": feed.get("market_mode", "UNKNOWN"),
            "symbol": feed.get("symbol", "UNKNOWN"),
            "timeframe_s": feed.get("timeframe_s", 0),
            "detail": ("Matching validated DEMO EURUSD OTC M15 champion available." if feed_ready and model.get("status") == "READY"
                       else "No validated OneBrain champion matches this exact account mode, pair and timeframe. Market data is stored, but prediction is blocked."),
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
    if not (feed["status"] == "CONNECTED" and feed.get("market_mode") == "DEMO"
            and feed.get("symbol") == "EURUSD_OTC" and feed.get("timeframe_s") == 900):
        raise HTTPException(status_code=503, detail="Signals not started: no validated model matches the selected account mode, pair and M15 timeframe. No fallback model will be used.")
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

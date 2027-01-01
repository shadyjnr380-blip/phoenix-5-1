"""Authenticated fail-closed control API for the ENGINE 3.0 PRO dashboard.

Signal and OTC-training adapters are deliberately fail-closed: until the
Pocket Option cloud feed and OTC-only training pipeline are installed and
validated, start requests are rejected rather than producing simulated status.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse\nfrom fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent
WEB = ROOT
app = FastAPI(title="ENGINE 3.0 PRO Control API", docs_url=None, redoc_url=None)\napp.add_middleware(\n    CORSMiddleware,\n    allow_origins=["https://appassets.androidplatform.net"],\n    allow_credentials=False,\n    allow_methods=["GET", "POST", "OPTIONS"],\n    allow_headers=["Authorization", "Content-Type"],\n)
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
                entry_price REAL NOT NULL,
                confidence REAL,
                source TEXT NOT NULL,
                outcome TEXT NOT NULL DEFAULT 'PENDING',
                exit_price REAL,
                result_detail TEXT
            )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS idx_predictions_created ON predictions(created_at)")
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

@app.get("/health")
def health():
    return {"status": "ok", "service": "ENGINE 3.0 PRO control gateway", "mode": "development", "feed": "unverified"}

def record_prediction(symbol: str, direction: str, created_at: str,
                      expiry_at: str, entry_price: float,
                      confidence: float | None = None,
                      source: str = "Pocket Option EUR/USD OTC") -> int:
    """Persist one forecast from the verified prediction runtime."""
    if symbol != "EURUSD_otc" or direction not in {"BUY", "SELL", "NO SIGNAL"}:
        raise ValueError("Only EUR/USD OTC BUY/SELL/NO SIGNAL forecasts may be journaled.")
    if source != "Pocket Option EUR/USD OTC":
        raise ValueError("Prediction source must be Pocket Option EUR/USD OTC.")
    with _db() as con:
        cur = con.execute(
            "INSERT INTO predictions(created_at,symbol,direction,expiry_at,entry_price,confidence,source) VALUES(?,?,?,?,?,?,?)",
            (created_at, symbol, direction, expiry_at, float(entry_price), confidence, source)
        )
        return int(cur.lastrowid)


_state: dict[str, Any] = {
    "signals": {"status": "STOPPED", "detail": "No signal worker started."},
    "training": {"status": "IDLE", "detail": "No OTC training job started.", "candidate": "Not available"},
    "activity": "Control API started; live services have not yet been verified.",
    "telegram_delivery_verified": False,
}

def _utc() -> str:
    return datetime.now(timezone.utc).isoformat()

def require_control_token(authorization: str | None = Header(default=None)) -> None:
    expected = os.getenv("ENGINE30_CONTROL_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=503, detail="Control API is locked: set ENGINE30_CONTROL_TOKEN in the deployment environment.")
    if authorization != f"Bearer {expected}":
        raise HTTPException(status_code=401, detail="Dashboard access token is missing or invalid.")

def _adapter(name: str):
    try:
        module_name, attr = name.rsplit(":", 1)
        module = __import__(module_name, fromlist=[attr])
        return getattr(module, attr)
    except (ImportError, AttributeError, ValueError):
        return None

def _feed_status() -> dict[str, str]:
    # The Android bridge currently exposes a phone-local API. It is not
    # reachable from Railway unless a secure cloud relay is deployed.
    check = _adapter("phoenix.pocket_option_runtime:feed_status")
    if check is None:
        return {"status": "NOT CONNECTED", "detail": "Pocket Option cloud relay is not installed."}
    try:
        result = check()
        if not isinstance(result, dict) or not result.get("healthy"):
            return {"status": "STALE / OFFLINE", "detail": str((result or {}).get("detail", "Feed health check failed."))}
        return {"status": "CONNECTED", "detail": str(result.get("detail", "Pocket Option EUR/USD OTC verified."))}
    except Exception as exc:
        return {"status": "ERROR", "detail": f"Feed check failed: {exc}"}

def _telegram_status() -> dict[str, str]:
    if not os.getenv("TELEGRAM_BOT_TOKEN") or not os.getenv("TELEGRAM_CHAT_ID"):
        return {"status": "NOT CONFIGURED"}
    with _lock:
        delivery_verified = bool(_state.get("telegram_delivery_verified"))
    if not delivery_verified:
        return {"status": "NOT DELIVERY-VERIFIED"}
    check = _adapter("phoenix.telegram_alerts:connection_status")
    if check is None:
        return {"status": "CONFIGURED, NOT VERIFIED"}
    try:
        result = check()
        return {"status": "CONNECTED" if result else "UNAVAILABLE"}
    except Exception:
        return {"status": "UNAVAILABLE"}

@app.get("/api/status")
def status(_: None = Depends(require_control_token)):
    feed = _feed_status()
    with _lock:
        signals = dict(_state["signals"])
        training = dict(_state["training"])
        activity = _state["activity"]
    training_status = _adapter("phoenix.otc_training:training_status")
    if training_status:
        try:
            training = training_status()
        except Exception:
            pass
    signal_adapter = _adapter("phoenix.pocket_option_runtime:start_signal_loop")
    stop_signal_adapter = _adapter("phoenix.pocket_option_runtime:stop_signal_loop")
    train_adapter = _adapter("phoenix.otc_training:start_training_job")
    stop_train_adapter = _adapter("phoenix.otc_training:stop_training_job")
    feed_ready = feed["status"] == "CONNECTED"
    return {
        "feed": feed,
        "signals": signals,
        "training": training,
        "telegram": _telegram_status(),
        "activity": activity,
        "notice": "Fail-closed safety: no signal can start without a healthy Pocket Option OTC cloud feed. Training must use OTC-only data and validate a candidate separately.",
        "controls": {
            "start_signals": bool(feed_ready and signal_adapter and _telegram_status()["status"] == "CONNECTED" and signals["status"] != "RUNNING"),
            "stop_signals": bool(stop_signal_adapter and signals["status"] == "RUNNING"),
            "start_training": bool(feed_ready and train_adapter and training["status"] not in ("RUNNING", "QUEUED")),
            "stop_training": bool(stop_train_adapter and training["status"] in ("RUNNING", "QUEUED")),
        },
    }

@app.post("/api/signals/start")
def start_signals(_: None = Depends(require_control_token)):
    feed = _feed_status()
    if feed["status"] != "CONNECTED":
        raise HTTPException(status_code=503, detail="Signals not started: Pocket Option EUR/USD OTC feed is not verified. No fallback data source will be used.")
    start = _adapter("phoenix.pocket_option_runtime:start_signal_loop")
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
    stop = _adapter("phoenix.pocket_option_runtime:stop_signal_loop")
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
    if feed["status"] != "CONNECTED":
        raise HTTPException(status_code=503, detail="Training not started: verified Pocket Option OTC data is unavailable.")
    start = _adapter("phoenix.otc_training:start_training_job")
    if start is None:
        raise HTTPException(status_code=503, detail="Training not started: the OTC-only candidate training and evaluation pipeline is not installed. Existing non-OTC training will not be used.")
    try:
        job = start()
        with _lock:
            _state["training"] = {"status": "QUEUED", "detail": "OTC candidate training requested.", "candidate": str(job or "Queued")}
            _state["activity"] = f"OTC training requested at {_utc()}."
        return {"ok": True, "message": "OTC training job queued."}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Training start failed: {exc}")

@app.post("/api/training/stop")
def stop_training(_: None = Depends(require_control_token)):
    stop = _adapter("phoenix.otc_training:stop_training_job")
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
def predictions(_: None = Depends(require_control_token)):
    with _db() as con:
        rows = con.execute("SELECT * FROM predictions ORDER BY created_at DESC LIMIT 100").fetchall()
    return {"items": [dict(row) for row in rows]}

def record_prediction_id_update(prediction_id: int, outcome: str, exit_price: float, detail: str = ""):
    if outcome not in {"PASS", "FAIL", "DRAW"}:
        raise ValueError("Outcome must be PASS, FAIL or DRAW.")
    with _db() as con:
        con.execute("UPDATE predictions SET outcome=?, exit_price=?, result_detail=? WHERE id=? AND outcome='PENDING'",
                    (outcome, float(exit_price), detail, int(prediction_id)))

@app.post("/api/predictions/resolve")
def resolve_predictions(_: None = Depends(require_control_token)):
    resolver = _adapter("phoenix.pocket_option_runtime:resolve_expired_predictions")
    if resolver is None:
        raise HTTPException(status_code=503, detail="Outcome checker is not installed; predictions remain pending rather than being guessed.")
    try:
        result = resolver(record_prediction_id_update)
        return {"ok": True, "resolved": int(result or 0)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Outcome resolution failed: {exc}")

@app.post("/api/learning/analyze")
def analyze_day(_: None = Depends(require_control_token)):
    learner = _adapter("phoenix.otc_training:analyze_daily_results")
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


@app.post("/api/telegram/verify")
def verify_telegram(_: None = Depends(require_control_token)):
    verifier = _adapter("phoenix.telegram_alerts:verify_delivery")
    if verifier is None:
        raise HTTPException(status_code=503, detail="Telegram delivery adapter is not installed.")
    try:
        result = verifier()
        with _lock:
            _state["telegram_delivery_verified"] = True
            _state["activity"] = f"Telegram delivery verified at {_utc()}."
        return result
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Telegram delivery verification failed: {exc}")

@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(WEB / "manifest.webmanifest", media_type="application/manifest+json")

@app.get("/service-worker.js")
def service_worker():
    return FileResponse(WEB / "service-worker.js", media_type="application/javascript")

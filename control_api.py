"""Authenticated control API for the PHOENIX 5.1 web dashboard.

Signal and OTC-training adapters are deliberately fail-closed: until the
Pocket Option cloud feed and OTC-only training pipeline are installed and
validated, start requests are rejected rather than producing simulated status.
"""
from __future__ import annotations

import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
app = FastAPI(title="PHOENIX 5.1 Control API", docs_url=None, redoc_url=None)
_lock = threading.RLock()
_state: dict[str, Any] = {
    "signals": {"status": "STOPPED", "detail": "No signal worker started."},
    "training": {"status": "IDLE", "detail": "No OTC training job started.", "candidate": "Not available"},
    "activity": "Control API started; live services have not yet been verified.",
}

def _utc() -> str:
    return datetime.now(timezone.utc).isoformat()

def require_control_token(authorization: str | None = Header(default=None)) -> None:
    expected = os.getenv("PHOENIX_CONTROL_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=503, detail="Control API is locked: set PHOENIX_CONTROL_TOKEN in the deployment environment.")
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

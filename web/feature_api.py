"""Authenticated mobile-control endpoints for PHOENIX 3.0 PRO."""
from __future__ import annotations
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from control_api import _db, _utc, _feed_status, _telegram_status, _adapter, require_read_access, require_control_token

router = APIRouter()

def _init_feature_tables():
    with _db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS phoenix_notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
            message TEXT NOT NULL, category TEXT NOT NULL DEFAULT 'SYSTEM',
            created_at TEXT NOT NULL, is_read INTEGER NOT NULL DEFAULT 0)""")
        con.execute("CREATE INDEX IF NOT EXISTS idx_phoenix_notifications_created ON phoenix_notifications(created_at DESC)")

_init_feature_tables()

class DeliverySetting(BaseModel):
    enabled: bool

@router.get("/api/learning/report")
def learning_report(_: None = Depends(require_read_access)):
    training_fn = _adapter("phoenix3.pocket_option_runtime:training_status")
    model_fn = _adapter("phoenix3.pocket_option_runtime:model_status")
    try: training = training_fn() if training_fn else {"status":"UNAVAILABLE","detail":"Learning runtime is not installed."}
    except Exception: training = {"status":"UNAVAILABLE","detail":"Learning status could not be read."}
    try: model = model_fn() if model_fn else {"status":"UNAVAILABLE","detail":"OTC model runtime is not installed."}
    except Exception: model = {"status":"UNAVAILABLE","detail":"Model status could not be read."}
    with _db() as con:
        stats = con.execute("SELECT COUNT(*) total,SUM(CASE WHEN outcome='PASS' THEN 1 ELSE 0 END) correct,SUM(CASE WHEN outcome IN ('PASS','FAIL','DRAW') THEN 1 ELSE 0 END) settled FROM predictions").fetchone()
        messages = [dict(x) for x in con.execute("SELECT id,title,message,category,created_at,is_read FROM phoenix_notifications ORDER BY created_at DESC LIMIT 30").fetchall()]
    total, correct, settled = int(stats['total'] or 0), int(stats['correct'] or 0), int(stats['settled'] or 0)
    return {
        "status": training.get("status", "UNAVAILABLE"),
        "detail": training.get("detail", "No learning detail available."),
        "progress": training.get("progress"),
        "candidate": training.get("candidate", "Not available"),
        "data_mode": training.get("data_mode"),
        "feed": training.get("feed"),
        "verified_m1_bars": training.get("verified_m1_bars"),
        "verified_m15_bars": training.get("verified_m15_bars"),
        "minimum_m15_bars_for_training": training.get("minimum_m15_bars_for_training"),
        "last_training_at": training.get("last_training_at"),
        "last_archive_review": training.get("last_archive_review"),
        "archive_review": training.get("archive_review"),
        "last_candidate_report": training.get("last_candidate_report"),
        "external_market_archive": training.get("external_market_archive"),
        "external_market_research": training.get("external_market_research"),
        "model": model,
        "performance": {
            "total": total, "correct": correct, "settled": settled,
            "accuracy_percent": round(correct * 100.0 / settled, 2) if settled else None,
        },
        "messages": messages,
    }

@router.get("/api/notifications")
def notifications(_: None = Depends(require_read_access)):
    with _db() as con:
        rows = [dict(x) for x in con.execute("SELECT id,title,message,category,created_at,is_read FROM phoenix_notifications ORDER BY created_at DESC LIMIT 100").fetchall()]
    return {"items":rows,"unread_count":sum(1 for x in rows if not x['is_read'])}

@router.post("/api/notifications/{notification_id}/read")
def mark_notification_read(notification_id:int, _:None=Depends(require_control_token)):
    with _db() as con: cur=con.execute("UPDATE phoenix_notifications SET is_read=1 WHERE id=?",(notification_id,))
    if not cur.rowcount: raise HTTPException(status_code=404,detail="Notification not found.")
    return {"ok":True,"id":notification_id,"is_read":True}

@router.delete("/api/notifications/{notification_id}")
def delete_notification(notification_id:int, _:None=Depends(require_control_token)):
    with _db() as con: cur=con.execute("DELETE FROM phoenix_notifications WHERE id=?",(notification_id,))
    if not cur.rowcount: raise HTTPException(status_code=404,detail="Notification not found.")
    return {"ok":True,"id":notification_id,"deleted":True}

@router.post("/api/telegram/delivery")
def set_telegram_delivery(setting:DeliverySetting, _:None=Depends(require_control_token)):
    with _db() as con:
        con.execute("INSERT INTO telegram_delivery_settings(id,predictions_enabled,updated_at) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET predictions_enabled=excluded.predictions_enabled,updated_at=excluded.updated_at",(1 if setting.enabled else 0,_utc()))
    return {"ok":True,"enabled":setting.enabled,"telegram":_telegram_status(),"message":"Telegram delivery preference saved; OneBrain was not changed."}

@router.get("/api/diagnostics")
def diagnostics(_:None=Depends(require_read_access)):
    feed, telegram = _feed_status(), _telegram_status()
    with _db() as con:
        db_info=con.execute("PRAGMA quick_check").fetchone()[0]
        journal=con.execute("SELECT COUNT(*) total,MAX(created_at) latest FROM predictions").fetchone()
        tick=con.execute("SELECT COUNT(*) total,MAX(received_at) latest FROM otc_ticks").fetchone()
        candles=con.execute("SELECT COUNT(*) total,MAX(received_at) latest FROM otc_history_candles").fetchone()
        bridge=con.execute("SELECT reported_at,hook_supported,hook_installed,websocket_seen,websocket_connected,authenticated,diagnostic_detail FROM otc_bridge_diagnostic WHERE id=1").fetchone()
        market_feeds=[dict(x) for x in con.execute("""SELECT h.market_mode,h.authenticated,h.websocket_connected,
            h.websocket_host,h.last_seen_at,COUNT(t.id) AS tick_count,MAX(t.timestamp_ms) AS latest_tick_ms
            FROM market_feed_heartbeat h LEFT JOIN market_ticks t ON t.market_mode=h.market_mode
            GROUP BY h.market_mode,h.authenticated,h.websocket_connected,h.websocket_host,h.last_seen_at
            ORDER BY h.market_mode""").fetchall()]
    def safe(name,fallback):
        fn=_adapter(name)
        try: return fn() if fn else fallback
        except Exception: return fallback
    signals=safe("phoenix3.pocket_option_runtime:signal_status",{"status":"UNAVAILABLE","detail":"Signal runtime unavailable."})
    model=safe("phoenix3.pocket_option_runtime:model_status",{"status":"UNAVAILABLE","detail":"OTC champion unavailable."})
    training=safe("phoenix3.pocket_option_runtime:training_status",{"status":"UNAVAILABLE","detail":"Training runtime unavailable."})
    market_feed_status="CONNECTED" if any(x["authenticated"] and x["websocket_connected"] for x in market_feeds) else "NOT CONNECTED"
    components=[{"name":"Unified Gateway","status":"ONLINE","detail":"Authenticated API process responded."},{"name":"Journal Database","status":"HEALTHY" if db_info=="ok" else "ERROR","detail":str(db_info)},{"name":"Pocket Option OTC Feed","status":feed['status'],"detail":feed['detail']},{"name":"Pocket Option DEMO/LIVE Market Relay","status":market_feed_status,"detail":str(market_feeds) if market_feeds else "No symbol- and mode-partitioned feed has reached the gateway."},{"name":"Pocket Bridge","status":"REPORTED" if bridge else "NO REPORT","detail":(bridge['diagnostic_detail'] or "Bridge has not reported diagnostics.") if bridge else "No legacy OTC diagnostic received."},{"name":"Prediction Brain","status":signals.get('status','UNKNOWN'),"detail":signals.get('detail','No signal detail.')},{"name":"OTC Champion Model","status":model.get('status','UNKNOWN'),"detail":model.get('detail','No model detail.')},{"name":"Learning Engine","status":training.get('status','UNKNOWN'),"detail":training.get('detail','No training detail.')},{"name":"Telegram","status":telegram['status'],"detail":telegram['detail']}]
    return {"checked_at":_utc(),"mode":"ISOLATED DEVELOPMENT / PAPER ONLY","components":components,"storage":{"prediction_records":int(journal['total'] or 0),"latest_prediction":journal['latest'],"otc_ticks":int(tick['total'] or 0),"latest_tick_received":tick['latest'],"otc_candles":int(candles['total'] or 0),"latest_candle_received":candles['latest'],"market_feeds":market_feeds}}

@router.post("/api/diagnostics/check")
def run_diagnostics(_:None=Depends(require_control_token)):
    return diagnostics()


@router.get("/api/market/candles")
def market_candles(timeframe_s: int = 900, limit: int = 80,
                   symbol: str = "EURUSD_otc", market_mode: str = "DEMO",
                   _: None = Depends(require_read_access)):
    import re
    allowed = (60, 300, 900, 3600, 14400, 86400)
    symbol = str(symbol).upper()
    market_mode = str(market_mode).upper()
    if timeframe_s not in allowed:
        raise HTTPException(status_code=422, detail="Unsupported chart timeframe.")
    if not re.fullmatch(r"[A-Z0-9]{3,16}(?:_[A-Z0-9]{2,12})?", symbol):
        raise HTTPException(status_code=422, detail="Invalid market symbol.")
    if market_mode not in {"DEMO", "LIVE"}:
        raise HTTPException(status_code=422, detail="Market mode must be DEMO or LIVE.")
    limit = max(1, min(int(limit), 200))
    source_tf = timeframe_s if timeframe_s in (60, 900) else 60
    source_limit = min(limit * max(1, timeframe_s // source_tf), 100000)
    with _db() as con:
        rows = con.execute(
            """SELECT timestamp_s,open,high,low,close,received_at,source
               FROM market_history_candles
               WHERE symbol=? AND market_mode=? AND timeframe_s=?
               ORDER BY timestamp_s DESC LIMIT ?""",
            (symbol, market_mode, source_tf, source_limit),
        ).fetchall()
        if not rows and symbol == "EURUSD_OTC" and market_mode == "DEMO":
            rows = con.execute(
                """SELECT timestamp_s,open,high,low,close,received_at,source
                   FROM otc_history_candles WHERE symbol='EURUSD_otc' AND timeframe_s=?
                   ORDER BY timestamp_s DESC LIMIT ?""",
                (source_tf, source_limit),
            ).fetchall()
    candles = [dict(row) for row in reversed(rows)]
    if source_tf != timeframe_s:
        grouped = {}
        for row in candles:
            bucket = (int(row["timestamp_s"]) // timeframe_s) * timeframe_s
            if bucket not in grouped:
                grouped[bucket] = {"timestamp_s":bucket,"open":row["open"],"high":row["high"],
                    "low":row["low"],"close":row["close"],"received_at":row["received_at"],"source":row["source"]}
            else:
                grouped[bucket]["high"] = max(grouped[bucket]["high"], row["high"])
                grouped[bucket]["low"] = min(grouped[bucket]["low"], row["low"])
                grouped[bucket]["close"] = row["close"]
                grouped[bucket]["received_at"] = row["received_at"]
        candles = list(grouped.values())[-limit:]
    else:
        candles = candles[-limit:]
    return {"symbol":symbol,"market_mode":market_mode,"timeframe_s":timeframe_s,
            "items":candles,"count":len(candles),
            "source":"Pocket Option " + market_mode if candles else None,
            "detail":"Verified symbol- and mode-partitioned Pocket Option candle history." if candles
                     else "No verified candle history for this symbol and account mode has reached the cloud relay."}

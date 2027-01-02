import importlib
import hashlib
import hmac
import sys
from pathlib import Path

from fastapi.testclient import TestClient


def _load_app(monkeypatch, tmp_path):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    monkeypatch.setenv("ENGINE30_JOURNAL_DB", str(tmp_path / "phoenix-test.sqlite3"))
    monkeypatch.setenv("ENGINE30_CONTROL_TOKEN", "test-control-token-12345678901234567890")
    sys.modules.pop("feature_api", None)
    sys.modules.pop("control_api", None)
    api = importlib.import_module("control_api")
    return api, TestClient(api.app)


def test_master_prediction_switch_starts_and_stops_canonical_worker(monkeypatch, tmp_path):
    api, client = _load_app(monkeypatch, tmp_path)
    calls = []
    def adapter(name):
        if name == "phoenix3.pocket_option_runtime:start_signal_loop":
            return lambda: calls.append("start")
        if name == "phoenix3.pocket_option_runtime:stop_signal_loop":
            return lambda: calls.append("stop")
        if name == "phoenix3.pocket_option_runtime:signal_status":
            return lambda: {"status":"RUNNING" if calls[-1:] == ["start"] else "STOPPED","detail":"test state"}
        return None
    monkeypatch.setattr(api, "_adapter", adapter)
    headers = {"Authorization":"Bearer test-control-token-12345678901234567890"}
    on = client.post("/api/telegram/notifications", json={"enabled":True}, headers=headers)
    assert on.status_code == 200
    assert on.json()["predictions_enabled"] is True
    assert calls == ["start"]
    off = client.post("/api/telegram/notifications", json={"enabled":False}, headers=headers)
    assert off.status_code == 200
    assert off.json()["predictions_enabled"] is False
    assert calls == ["start", "stop"]
    read_key = hmac.new(
        b"test-control-token-12345678901234567890",
        b"phoenix3-telegram-client-v1",
        hashlib.sha256,
    ).hexdigest()
    bot_switch = client.post(
        "/api/telegram/predictions-switch", json={"enabled":True},
        headers={"X-Phoenix-Telegram-Key":read_key},
    )
    assert bot_switch.status_code == 200
    assert bot_switch.json()["predictions_enabled"] is True
    assert calls == ["start", "stop", "start"]


def test_notifications_and_diagnostics_are_authenticated(monkeypatch, tmp_path):
    _, client = _load_app(monkeypatch, tmp_path)
    assert client.get("/api/notifications").status_code == 401
    assert client.get("/api/diagnostics").status_code == 401


def test_candle_timeframes_are_allowlisted(monkeypatch, tmp_path):
    _, client = _load_app(monkeypatch, tmp_path)
    headers = {"Authorization":"Bearer test-control-token-12345678901234567890"}
    response = client.get("/api/market/candles?timeframe_s=300", headers=headers)
    assert response.status_code == 200
    assert response.json()["timeframe_s"] == 300
    unsupported = client.get("/api/market/candles?timeframe_s=120", headers=headers)
    assert unsupported.status_code == 422


def test_market_ingest_keeps_demo_live_partitions_and_legacy_otc_runtime(monkeypatch, tmp_path):
    api, client = _load_app(monkeypatch, tmp_path)
    control_key = "test-control-token-12345678901234567890"
    feed_key = hmac.new(
        control_key.encode("utf-8"), b"phoenix3-feed-ingest-v1", hashlib.sha256
    ).hexdigest()
    now_ms = int(__import__("time").time() * 1000)
    headers = {"X-Feed-Key": feed_key}
    demo = client.post("/api/feed/market-ingest", headers=headers, json={
        "market_mode": "DEMO",
        "websocket_host": "demo-api-eu.po.market",
        "authenticated": True,
        "websocket_connected": True,
        "ticks": [{"symbol": "EURUSD_otc", "timestamp": now_ms, "price": 1.09}],
        "history": [{
            "symbol": "EURUSD_otc", "period": 60,
            "candles": [{"timestamp": now_ms / 1000, "open": 1.08,
                         "high": 1.10, "low": 1.07, "close": 1.09}],
        }],
    })
    assert demo.status_code == 200
    assert demo.json()["accepted"] == 1
    assert demo.json()["accepted_history"] == 1

    live = client.post("/api/feed/market-ingest", headers=headers, json={
        "market_mode": "LIVE",
        "websocket_host": "api-eu.po.market",
        "authenticated": True,
        "websocket_connected": True,
        "ticks": [{"symbol": "GBPUSD", "timestamp": now_ms, "price": 1.27}],
        "history": [],
    })
    assert live.status_code == 200
    with api._db() as con:
        partitions = con.execute(
            "SELECT symbol,market_mode FROM market_ticks ORDER BY market_mode"
        ).fetchall()
        legacy = con.execute(
            "SELECT COUNT(*) FROM otc_ticks WHERE symbol='EURUSD_otc'"
        ).fetchone()[0]
        assert legacy == 1
    assert [(row["symbol"], row["market_mode"]) for row in partitions] == [
        ("EURUSD_OTC", "DEMO"), ("GBPUSD", "LIVE")
    ]

    mismatch = client.post("/api/feed/market-ingest", headers=headers, json={
        "market_mode": "LIVE", "websocket_host": "demo-api-eu.po.market",
        "authenticated": True, "websocket_connected": True, "ticks": [], "history": [],
    })
    assert mismatch.status_code == 422

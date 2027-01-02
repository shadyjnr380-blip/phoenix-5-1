from __future__ import annotations

import sqlite3
import time

from fastapi.testclient import TestClient

import control_api


def setup_client(tmp_path, monkeypatch):
    monkeypatch.setattr(control_api, "DB_PATH", tmp_path / "feed-test.sqlite3")
    monkeypatch.setenv("ENGINE30_FEED_INGEST_TOKEN", "test-feed-key")
    control_api._init_db()
    return TestClient(control_api.app)


def test_live_pair_ingestion_is_separate_from_demo(tmp_path, monkeypatch):
    client = setup_client(tmp_path, monkeypatch)
    now_ms = int(time.time() * 1000)

    live = client.post(
        "/api/feed/ingest",
        headers={"X-Feed-Key": "test-feed-key"},
        json={
            "symbol": "GBPJPY",
            "account_mode": "LIVE",
            "timeframe_s": 300,
            "source": "Pocket Option LIVE GBPJPY",
            "websocket_host": "stream-eu.po.market",
            "authenticated": True,
            "websocket_connected": True,
            "ticks": [{"symbol": "GBPJPY", "timestamp": now_ms, "price": 190.25}],
            "history": [],
        },
    )
    assert live.status_code == 200
    assert live.json()["feed"]["status"] == "CONNECTED"

    demo = client.post(
        "/api/feed/ingest",
        headers={"X-Feed-Key": "test-feed-key"},
        json={
            "symbol": "EURUSD_OTC",
            "account_mode": "DEMO",
            "timeframe_s": 900,
            "source": "Pocket Option DEMO EURUSD_OTC",
            "websocket_host": "demo-api-eu.po.market",
            "authenticated": True,
            "websocket_connected": True,
            "ticks": [{"symbol": "EURUSD_OTC", "timestamp": now_ms, "price": 1.05}],
            "history": [],
        },
    )
    assert demo.status_code == 200
    assert demo.json()["feed"]["account_mode"] == "DEMO"

    with sqlite3.connect(control_api.DB_PATH) as db:
        rows = db.execute(
            "SELECT account_mode,symbol,price FROM market_feed_ticks ORDER BY account_mode"
        ).fetchall()
    assert rows == [("DEMO", "EURUSD_OTC", 1.05), ("LIVE", "GBPJPY", 190.25)]


def test_ingest_rejects_unknown_mode_and_unverified_host(tmp_path, monkeypatch):
    client = setup_client(tmp_path, monkeypatch)
    now_ms = int(time.time() * 1000)
    payload = {
        "symbol": "EURUSD",
        "account_mode": "UNKNOWN",
        "timeframe_s": 900,
        "source": "Pocket Option UNKNOWN EURUSD",
        "websocket_host": "demo-api-eu.po.market",
        "authenticated": True,
        "websocket_connected": True,
        "ticks": [{"symbol": "EURUSD", "timestamp": now_ms, "price": 1.05}],
        "history": [],
    }
    response = client.post("/api/feed/ingest", headers={"X-Feed-Key": "test-feed-key"}, json=payload)
    assert response.status_code == 422

    payload["account_mode"] = "DEMO"
    payload["source"] = "Pocket Option DEMO EURUSD"
    payload["websocket_host"] = "untrusted.example"
    response = client.post("/api/feed/ingest", headers={"X-Feed-Key": "test-feed-key"}, json=payload)
    assert response.status_code == 422


def test_ingest_rejects_duplicate_only_batches(tmp_path, monkeypatch):
    client = setup_client(tmp_path, monkeypatch)
    now_ms = int(time.time() * 1000)
    payload = {
        "symbol": "EURUSD_OTC",
        "account_mode": "DEMO",
        "timeframe_s": 900,
        "source": "Pocket Option DEMO EURUSD_OTC",
        "websocket_host": "demo-api-eu.po.market",
        "authenticated": True,
        "websocket_connected": True,
        "ticks": [{"symbol": "EURUSD_OTC", "timestamp": now_ms, "price": 1.05}],
        "history": [],
    }
    headers = {"X-Feed-Key": "test-feed-key"}
    assert client.post("/api/feed/ingest", headers=headers, json=payload).status_code == 200
    assert client.post("/api/feed/ingest", headers=headers, json=payload).status_code == 409

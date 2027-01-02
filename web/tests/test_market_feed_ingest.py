from __future__ import annotations

import importlib
import sqlite3
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient


def setup_client(tmp_path, monkeypatch):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    monkeypatch.setenv("ENGINE30_FEED_INGEST_TOKEN", "test-market-feed-key")
    monkeypatch.setenv("ENGINE30_CONTROL_TOKEN", "test-control-token-for-feed-tests")
    sys.modules.pop("control_api", None)
    api = importlib.import_module("control_api")
    monkeypatch.setattr(api, "DB_PATH", tmp_path / "market-feed.sqlite3")
    api._init_db()
    return api, TestClient(api.app)


def test_demo_and_live_pairs_are_stored_in_separate_partitions(tmp_path, monkeypatch):
    api,client=setup_client(tmp_path,monkeypatch)
    now_ms=int(time.time()*1000)
    headers={"X-Feed-Key":"test-market-feed-key"}
    feeds=[
        ("LIVE","GBPJPY","api-eu.po.market",300,190.25),
        ("DEMO","EURUSD_OTC","demo-api-eu.po.market",900,1.05),
    ]
    for mode,symbol,host,period,price in feeds:
        response=client.post("/api/feed/market-ingest",headers=headers,json={
            "market_mode":mode,"selected_symbol":symbol,"websocket_host":host,"timeframe_s":period,
            "authenticated":True,"websocket_connected":True,
            "ticks":[{"symbol":symbol,"timestamp":now_ms,"price":price}],"history":[],
        })
        assert response.status_code==200
        assert response.json()["accepted"]==1
        assert response.json()["feeds"][0]["status"]=="CONNECTED"
    with sqlite3.connect(api.DB_PATH) as db:
        rows=db.execute("SELECT market_mode,symbol,price FROM market_ticks ORDER BY market_mode").fetchall()
        heartbeats=db.execute("SELECT market_mode,symbol,timeframe_s FROM market_feed_heartbeats ORDER BY market_mode").fetchall()
    assert rows==[("DEMO","EURUSD_OTC",1.05),("LIVE","GBPJPY",190.25)]
    assert heartbeats==[("DEMO","EURUSD_OTC",900),("LIVE","GBPJPY",300)]


def test_market_ingest_rejects_unverified_mode_and_timeframe(tmp_path, monkeypatch):
    client=setup_client(tmp_path,monkeypatch)
    now_ms=int(time.time()*1000)
    headers={"X-Feed-Key":"test-market-feed-key"}
    base={"market_mode":"LIVE","selected_symbol":"EURUSD","websocket_host":"demo-api-eu.po.market","timeframe_s":300,
          "authenticated":True,"websocket_connected":True,
          "ticks":[{"symbol":"EURUSD","timestamp":now_ms,"price":1.05}],"history":[]}
    response=client.post("/api/feed/market-ingest",headers=headers,json=base)
    assert response.status_code==422
    base["market_mode"]="DEMO"
    base["timeframe_s"]=17
    response=client.post("/api/feed/market-ingest",headers=headers,json=base)
    assert response.status_code==422


def test_selection_updates_before_new_market_ticks_arrive(tmp_path, monkeypatch):
    client=setup_client(tmp_path,monkeypatch)
    response=client.post("/api/feed/market-ingest",headers={"X-Feed-Key":"test-market-feed-key"},json={
        "market_mode":"LIVE","selected_symbol":"GBPJPY","websocket_host":"api-eu.po.market",
        "timeframe_s":300,"authenticated":True,"websocket_connected":True,"ticks":[],"history":[],
    })
    assert response.status_code==200
    assert response.json()["selected_feed"]["status"]=="NOT CONNECTED"
    with sqlite3.connect(control_api.DB_PATH) as db:
        row=db.execute("SELECT market_mode,symbol,timeframe_s FROM market_feed_selection WHERE id=1").fetchone()
        heartbeat=db.execute("SELECT COUNT(*) FROM market_feed_heartbeats").fetchone()[0]
    assert row==("LIVE","GBPJPY",300)
    assert heartbeat==0

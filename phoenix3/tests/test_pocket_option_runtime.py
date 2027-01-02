from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pandas as pd

from phoenix3 import pocket_option_runtime as runtime


def make_db(tmp_path, monkeypatch):
    db_path = tmp_path / "otc-runtime.sqlite3"
    monkeypatch.setattr(runtime, "DB_PATH", db_path)
    with sqlite3.connect(db_path) as db:
        db.execute("""CREATE TABLE otc_ticks (
            id INTEGER PRIMARY KEY, symbol TEXT, timestamp_ms INTEGER, price REAL,
            received_at TEXT, source TEXT, websocket_host TEXT,
            UNIQUE(symbol,timestamp_ms,price)
        )""")
        db.execute("""CREATE TABLE otc_feed_heartbeat (
            id INTEGER PRIMARY KEY, authenticated INTEGER, websocket_connected INTEGER,
            websocket_host TEXT, last_seen_at TEXT
        )""")
        db.execute("""CREATE TABLE predictions (
            id INTEGER PRIMARY KEY, created_at TEXT, symbol TEXT, direction TEXT,
            expiry_at TEXT, entry_price REAL, confidence REAL, source TEXT,
            outcome TEXT DEFAULT 'PENDING', exit_price REAL, result_detail TEXT
        )""")
        db.execute("""CREATE TABLE otc_history_candles (id INTEGER PRIMARY KEY, symbol TEXT, timeframe_s INTEGER, timestamp_s INTEGER, open REAL, high REAL, low REAL, close REAL, received_at TEXT, source TEXT, websocket_host TEXT, UNIQUE(symbol,timeframe_s,timestamp_s))""")
        db.execute("""CREATE TABLE market_ticks (id INTEGER PRIMARY KEY, symbol TEXT, market_mode TEXT, timestamp_ms INTEGER, price REAL, received_at TEXT, source TEXT, websocket_host TEXT, UNIQUE(symbol,market_mode,timestamp_ms,price))""")
        db.execute("""CREATE TABLE market_history_candles (id INTEGER PRIMARY KEY, symbol TEXT, market_mode TEXT, timeframe_s INTEGER, timestamp_s INTEGER, open REAL, high REAL, low REAL, close REAL, received_at TEXT, source TEXT, websocket_host TEXT, UNIQUE(symbol,market_mode,timeframe_s,timestamp_s))""")
        db.execute("""CREATE TABLE market_feed_heartbeats (market_mode TEXT, symbol TEXT, timeframe_s INTEGER, authenticated INTEGER, websocket_connected INTEGER, websocket_host TEXT, last_seen_at TEXT, last_tick_at_ms INTEGER, PRIMARY KEY(market_mode,symbol))""")
        db.execute("""CREATE TABLE market_feed_selection (id INTEGER PRIMARY KEY, market_mode TEXT, symbol TEXT, timeframe_s INTEGER, websocket_host TEXT, reported_at TEXT)""")
    return db_path


def test_feed_status_fails_closed_without_verified_ticks(tmp_path, monkeypatch):
    make_db(tmp_path, monkeypatch)
    status = runtime.feed_status()
    assert status["status"] == "NOT CONNECTED"
    assert "No authenticated" in status["detail"]


def test_feed_status_accepts_only_fresh_authenticated_demo_heartbeat(tmp_path, monkeypatch):
    db_path = make_db(tmp_path, monkeypatch)
    now = datetime.now(timezone.utc)
    timestamp_ms = int(now.timestamp() * 1000)
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO otc_ticks VALUES(NULL,'EURUSD_otc',?,?,?,?,'demo-api-eu.po.market')",
                   (timestamp_ms, 1.05, now.isoformat(), "Pocket Option EUR/USD OTC"))
        db.execute("INSERT INTO otc_feed_heartbeat VALUES(1,1,1,'demo-api-eu.po.market',?)",
                   (now.isoformat(),))
    assert runtime.feed_status()["status"] == "CONNECTED"


def test_feed_status_rejects_wrong_host_and_stale_ticks(tmp_path, monkeypatch):
    db_path = make_db(tmp_path, monkeypatch)
    old = datetime.now(timezone.utc) - timedelta(minutes=2)
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO otc_ticks VALUES(NULL,'EURUSD_otc',?,?,?,?,'other-feed.example')",
                   (int(old.timestamp()*1000), 1.05, old.isoformat(), "Pocket Option EUR/USD OTC"))
        db.execute("INSERT INTO otc_feed_heartbeat VALUES(1,1,1,'other-feed.example',?)",
                   (datetime.now(timezone.utc).isoformat(),))
    assert runtime.feed_status()["status"] == "REJECTED"


def test_live_ticks_aggregate_to_completed_m1_and_m15_bars(tmp_path, monkeypatch):
    db_path = make_db(tmp_path, monkeypatch)
    start = pd.Timestamp.now(tz="UTC").floor("15min").to_pydatetime() - timedelta(minutes=60)
    rows = []
    for minute in range(60):
        for second, delta in ((5, 0.0), (35, 0.0001)):
            ts = start + timedelta(minutes=minute, seconds=second)
            rows.append(("EURUSD_otc", int(ts.timestamp()*1000), 1.05 + minute*0.00001 + delta,
                         ts.isoformat(), "Pocket Option EUR/USD OTC", "demo-api-eu.po.market"))
    with sqlite3.connect(db_path) as db:
        db.executemany(
            "INSERT INTO otc_ticks(symbol,timestamp_ms,price,received_at,source,websocket_host) VALUES(?,?,?,?,?,?)",
            rows,
        )
    m1, m15 = runtime.load_verified_candles()
    assert len(m1) >= 35
    assert len(m15) >= 2
    assert m1.index.tz is not None and m15.index.tz is not None
    assert ((m15.index.minute % 15) == 0).all()
    assert (m15.high >= m15.low).all()


def test_candidate_promotion_requires_real_locked_test_evidence():
    report = {
        "forced_direction_test": {
            "wins": 70, "losses": 30, "accuracy_pct_excluding_ties": 70.0,
            "accuracy_wilson_95_pct_excluding_ties": [60.0, 78.0],
            "expectancy_per_stake": 0.25,
        },
        "qualified_side_validation": {"BUY": {"validated": True}, "SELL": {"validated": False}},
    }
    assert runtime._candidate_passes(report) is True
    report["forced_direction_test"]["accuracy_wilson_95_pct_excluding_ties"] = [49.0, 75.0]
    assert runtime._candidate_passes(report) is False


def test_master_switch_can_start_signal_worker_while_waiting_for_otc_champion(tmp_path, monkeypatch):
    make_db(tmp_path, monkeypatch)
    monkeypatch.setattr(runtime, "MODEL_DIR", tmp_path / "no-model")
    started = []

    class FakeThread:
        def __init__(self, target, name, daemon):
            self.target = target
            self.name = name
            self.daemon = daemon
        def is_alive(self):
            return False
        def start(self):
            started.append(self.name)

    monkeypatch.setattr(runtime.threading, "Thread", FakeThread)
    monkeypatch.setattr(runtime, "_signal_thread", None)
    result = runtime.start_signal_loop()
    assert result["status"] == "RUNNING"
    assert started == ["phoenix-otc-signals"]
    assert runtime._state_get("signals_enabled") == "1"
    runtime.stop_signal_loop()
    assert runtime._state_get("signals_enabled") == "0"



def test_history_m1_candles_are_loaded_without_fabricating_ticks(tmp_path, monkeypatch):
    db_path = make_db(tmp_path, monkeypatch)
    start = pd.Timestamp.now(tz="UTC").floor("15min").to_pydatetime() - timedelta(minutes=60)
    rows = []
    for minute in range(60):
        ts = start + timedelta(minutes=minute)
        price = 1.05 + minute * 0.00001
        rows.append(("EURUSD_otc", 60, int(ts.timestamp()), price, price + 0.00002,
                     price - 0.00002, price + 0.00001, ts.isoformat(),
                     "Pocket Option EUR/USD OTC", "demo-api-eu.po.market"))
    with sqlite3.connect(db_path) as db:
        db.executemany(
            """INSERT INTO otc_history_candles
            (symbol,timeframe_s,timestamp_s,open,high,low,close,received_at,source,websocket_host)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
    m1, m15 = runtime.load_verified_candles()
    assert len(m1) >= 30
    assert len(m15) >= 2
    assert m1.iloc[0]["open"] == rows[0][3]



def test_m15_archive_remains_available_without_m1_execution_history(tmp_path, monkeypatch):
    db_path = make_db(tmp_path, monkeypatch)
    start = pd.Timestamp.now(tz="UTC").floor("15min").to_pydatetime() - timedelta(minutes=150)
    rows = []
    for bar in range(10):
        ts = start + timedelta(minutes=15 * bar)
        price = 1.05 + bar * 0.0001
        rows.append(("EURUSD_otc", 900, int(ts.timestamp()), price, price + 0.0002,
                     price - 0.0002, price + 0.0001, ts.isoformat(),
                     "Pocket Option EUR/USD OTC", "demo-api-eu.po.market"))
    with sqlite3.connect(db_path) as db:
        db.executemany(
            """INSERT INTO otc_history_candles
            (symbol,timeframe_s,timestamp_s,open,high,low,close,received_at,source,websocket_host)
            VALUES(?,?,?,?,?,?,?,?,?,?)""",
            rows,
        )
    m1, m15 = runtime.load_verified_candles()
    assert m1.empty
    assert len(m15) == 10
    assert m15.index.tz is not None


def test_archive_market_review_runs_without_live_feed_or_m1(tmp_path, monkeypatch):
    make_db(tmp_path, monkeypatch)
    monkeypatch.setattr(runtime, "REVIEW_DIR", tmp_path / "reviews")
    index = pd.date_range(
        end=pd.Timestamp.now(tz="UTC").floor("15min"),
        periods=240, freq="15min", tz="UTC"
    )
    close = pd.Series([1.05 + (i % 18) * 0.00001 for i in range(len(index))], index=index)
    m15 = pd.DataFrame({
        "open": close.shift(1).fillna(close.iloc[0]),
        "high": close + 0.0001,
        "low": close - 0.0001,
        "close": close,
    }, index=index)
    m1 = pd.DataFrame(columns=["open", "high", "low", "close"],
                      index=pd.DatetimeIndex([], tz="UTC"))
    report = runtime._write_archive_market_review(
        m15, m1, {"status": "STALE / OFFLINE"}
    )
    assert report["status"] == "ARCHIVE_PATTERN_REVIEW"
    assert report["feed_status"] == "STALE / OFFLINE"
    assert report["m15_bars"] == 240
    assert report["execution_validation"].startswith("UNAVAILABLE")
    assert report["live_prediction_allowed"] is False
    assert (tmp_path / "reviews" / "latest_archive_market_review.json").is_file()


def test_training_readiness_is_not_gated_by_live_feed(tmp_path, monkeypatch):
    make_db(tmp_path, monkeypatch)
    monkeypatch.setattr(runtime, "MIN_M15_BARS", 2)
    monkeypatch.setattr(runtime, "_has_locked_month_history", lambda frame: True)
    index = pd.date_range("2026-01-01", periods=40, freq="15min", tz="UTC")
    m15 = pd.DataFrame({"open": 1.05, "high": 1.06, "low": 1.04, "close": 1.055}, index=index)
    m1_index = pd.date_range("2026-01-01", periods=40, freq="min", tz="UTC")
    m1 = pd.DataFrame({"open": 1.05, "high": 1.06, "low": 1.04, "close": 1.055}, index=m1_index)
    assert runtime.feed_status()["status"] == "NOT CONNECTED"
    assert runtime._has_locked_month_history(m15) is True
    assert runtime._candidate_data_ready(m1, m15) is True



def test_live_pair_feed_is_partitioned_from_demo_eurusd(tmp_path, monkeypatch):
    db_path=make_db(tmp_path,monkeypatch)
    now=datetime.now(timezone.utc)
    timestamp_ms=int(now.timestamp()*1000)
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO market_ticks VALUES(NULL,'GBPJPY','LIVE',?,?,?,?,'api-eu.po.market')",
                   (timestamp_ms,190.25,now.isoformat(),"Pocket Option LIVE"))
        db.execute("INSERT INTO market_feed_heartbeats VALUES('LIVE','GBPJPY',300,1,1,'api-eu.po.market',?,?)",
                   (now.isoformat(),timestamp_ms))
    assert runtime.feed_status("LIVE","GBPJPY")["status"]=="CONNECTED"
    assert runtime.feed_status("DEMO","GBPJPY")["status"]=="NOT CONNECTED"
    m1,m5=runtime.load_verified_candles("LIVE","GBPJPY",300)
    assert m1.empty and m5.empty


def test_five_minute_history_is_not_relabelled_as_m15(tmp_path, monkeypatch):
    db_path=make_db(tmp_path,monkeypatch)
    start=pd.Timestamp.now(tz="UTC").floor("5min")-pd.Timedelta(minutes=30)
    rows=[]
    for bar in range(6):
        ts=start+pd.Timedelta(minutes=5*bar)
        price=190.0+bar*.01
        rows.append(("GBPJPY","LIVE",300,int(ts.timestamp()),price,price+.02,price-.02,price+.01,
                     ts.isoformat(),"Pocket Option LIVE","api-eu.po.market"))
    with sqlite3.connect(db_path) as db:
        db.executemany("""INSERT INTO market_history_candles
            (symbol,market_mode,timeframe_s,timestamp_s,open,high,low,close,received_at,source,websocket_host)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",rows)
    m1,m5=runtime.load_verified_candles("LIVE","GBPJPY",300)
    assert m1.empty
    assert len(m5)==6
    assert runtime.load_verified_candles("LIVE","GBPJPY",900)[1].empty


def test_onebrain_blocks_model_mismatch_for_live_and_non_m15_routes():
    assert runtime.prediction_route_status("LIVE","EURUSD_OTC",900)["status"]=="BLOCKED"
    assert runtime.prediction_route_status("DEMO","EURUSD_OTC",300)["status"]=="BLOCKED"
    assert runtime.prediction_route_status("DEMO","GBPJPY",900)["status"]=="BLOCKED"


def test_selected_feed_changes_before_tick_arrival(tmp_path, monkeypatch):
    db_path=make_db(tmp_path,monkeypatch)
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO market_feed_selection VALUES(1,'LIVE','GBPJPY',300,'api-eu.po.market',?)",
                   (datetime.now(timezone.utc).isoformat(),))
    selected=runtime.selected_feed()
    assert selected["market_mode"]=="LIVE"
    assert selected["symbol"]=="GBPJPY"
    assert selected["timeframe_s"]==300
    assert runtime.feed_status("LIVE","GBPJPY")["status"]=="NOT CONNECTED"

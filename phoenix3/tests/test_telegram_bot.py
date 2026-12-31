from __future__ import annotations

import asyncio
import logging
import sqlite3
from datetime import datetime, timedelta, timezone

import pandas as pd

from phoenix3.telegram_bot import PhoenixTelegramBot
from phoenix3.itick_collector import _metric_snapshot


class FakeCollector:
    def __init__(self, frame):
        self.frame = frame

    def load_m1(self, pair):
        return self.frame


class FakeTelegramClient:
    def __init__(self):
        self.messages = []

    async def post(self, url, json):
        self.messages.append(json["text"])
        class Response:
            def raise_for_status(self):
                return None
            def json(self):
                return {"ok": True}
        return Response()


def make_bot(tmp_path, frame=None):
    bot = PhoenixTelegramBot.__new__(PhoenixTelegramBot)
    bot.db_path = tmp_path / "phoenix-test.sqlite3"
    bot.token = "unit-test-token"
    bot.collector = FakeCollector(frame if frame is not None else pd.DataFrame())
    with bot.connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS phoenix3_forecast_results (
            signal_candle TEXT PRIMARY KEY, pair TEXT NOT NULL,
            direction TEXT NOT NULL, qualified_direction TEXT NOT NULL,
            entry_time TEXT NOT NULL, expiry_time TEXT NOT NULL,
            entry_price REAL, exit_price REAL, forced_result TEXT,
            qualified_result TEXT, settled_at TEXT, notified_at TEXT
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS phoenix3_telegram_state (
            key TEXT PRIMARY KEY, value TEXT NOT NULL
        )""")
    return bot


def test_format_signal_uses_selected_prediction_close_time(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    result = bot.format_signal([{
        "pair": "EURUSD", "close_time": close_time,
        "directional_forecast": "BUY", "qualified_signal": "WAIT",
        "forecast_confidence": 0.61, "consensus_agreement_pct": 67,
    }])
    assert "SIGNAL: WAIT" in result
    assert "No trade this time." in result
    assert "Direction:" not in result
    assert "confidence" not in result.lower()


def test_scheduled_signal_is_suppressed_after_entry_window(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime.now(timezone.utc) - timedelta(minutes=3)
    assert bot.format_signal([{
        "pair": "GBPUSD", "close_time": close_time,
        "directional_forecast": "SELL", "qualified_signal": "WAIT",
        "forecast_confidence": 0.55, "consensus_agreement_pct": 67,
    }], scheduled=True) == ""


def test_forecast_settles_from_entry_open_to_expiry_bar_close(tmp_path):
    close_time = datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=20)
    entry_time = close_time + timedelta(minutes=1)
    times = [entry_time + timedelta(minutes=i) for i in range(15)]
    frame = pd.DataFrame(
        {"open": [1.1000] * 15, "close": [1.1000] * 14 + [1.1010]},
        index=pd.DatetimeIndex(times),
    )
    bot = make_bot(tmp_path, frame)
    prediction = {
        "pair": "EURUSD", "close_time": close_time,
        "directional_forecast": "BUY", "qualified_signal": "WAIT",
    }
    bot.record_forecast(prediction)
    client = FakeTelegramClient()
    asyncio.run(bot.settle_due_forecasts(client, 123))
    with bot.connect() as db:
        row = db.execute(
            "SELECT entry_price,exit_price,forced_result,qualified_result,settled_at,notified_at "
            "FROM phoenix3_forecast_results"
        ).fetchone()
    assert row[0] == 1.1
    assert row[1] == 1.101
    assert row[2] == "WIN"
    assert row[3] == "WAIT"
    assert row[4] and row[5]
    assert len(client.messages) == 1


def test_transport_loggers_are_disabled_to_protect_telegram_token():
    assert logging.getLogger("httpx").disabled is True
    assert logging.getLogger("httpcore").disabled is True



def test_metric_snapshot_preserves_separate_validation_tracks():
    metrics = {
        "rows": 100, "signals": 25, "coverage_pct": 25.0,
        "accuracy_pct_excluding_ties": 54.0, "wins": 27, "losses": 23,
        "brier_score": 0.19, "internal_debug": "must not leak",
    }
    snapshot = _metric_snapshot(metrics)
    assert snapshot["rows"] == 100
    assert snapshot["signals"] == 25
    assert snapshot["accuracy_pct_excluding_ties"] == 54.0
    assert "internal_debug" not in snapshot



def test_format_signal_shows_buy_only_when_qualified(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    result = bot.format_signal([{
        "pair": "EURUSD", "close_time": close_time,
        "directional_forecast": "BUY", "qualified_signal": "BUY",
        "forecast_confidence": 0.75, "consensus_agreement_pct": 90,
    }])
    assert "SIGNAL: BUY" in result
    assert f"ENTRY: {(close_time + timedelta(minutes=1)):%H:%M UTC}" in result
    assert f"EXPIRY: {(close_time + timedelta(minutes=16)):%H:%M UTC}" in result
    assert "confidence" not in result.lower()

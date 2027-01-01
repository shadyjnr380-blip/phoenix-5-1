from __future__ import annotations

import asyncio
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import httpx

from phoenix3.telegram_bot import PhoenixTelegramBot, _safe_telegram_error


def make_bot(tmp_path):
    bot = PhoenixTelegramBot.__new__(PhoenixTelegramBot)
    bot.db_path = tmp_path / "phoenix-test.sqlite3"
    bot.token = "unit-test-token"
    bot.canonical_api = "https://canonical.example"
    bot.canonical_token = "test-canonical-token"
    with bot.connect() as db:
        db.execute("CREATE TABLE IF NOT EXISTS phoenix3_telegram_state (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    return bot


def test_telegram_reads_only_canonical_otc_journal(tmp_path):
    bot = make_bot(tmp_path)
    called = {}
    class FakeResponse:
        def raise_for_status(self): pass
        def json(self):
            return {"items": [
                {"id": 7, "symbol": "EURUSD_otc", "direction": "BUY",
                 "created_at": "2027-01-01T12:00:00+00:00", "expiry_at": "2027-01-01T12:16:00+00:00",
                 "entry_price": 1.05, "confidence": 0.63, "source": "Pocket Option EUR/USD OTC", "outcome": "PENDING"},
                {"id": 8, "symbol": "EURUSD", "direction": "SELL",
                 "created_at": "2027-01-01T12:00:00+00:00", "source": "iTick", "outcome": "PENDING"},
            ]}
    class FakeClient:
        async def get(self, url, headers, timeout):
            called.update(url=url, headers=headers, timeout=timeout)
            return FakeResponse()
    items = asyncio.run(bot.predictions(FakeClient()))
    assert len(items) == 1
    assert items[0]["prediction_id"] == 7
    assert items[0]["directional_forecast"] == "BUY"
    assert called["url"] == "https://canonical.example/api/predictions"
    assert called["headers"] == {"X-Phoenix-Telegram-Key": "test-canonical-token"}
    assert called["timeout"] == 20.0


def test_missing_canonical_configuration_fails_closed(tmp_path):
    bot = make_bot(tmp_path)
    bot.canonical_api = ""
    class FakeClient:
        async def get(self, *args, **kwargs):
            raise AssertionError("No HTTP request should be made without canonical configuration.")
    assert asyncio.run(bot.predictions(FakeClient())) == []
    message = bot.availability_status_text()
    assert "not configured" in message.lower()
    assert "fallback" in message.lower()


def test_format_signal_uses_shared_prediction_contract(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
    message = bot.format_signal([{
        "prediction_id": 42, "pair": "EURUSD_otc", "close_time": close_time,
        "directional_forecast": "BUY", "forecast_confidence": 0.72,
        "entry_price": 1.05,
    }], now=close_time)
    assert "PHOENIX 3.0 PRO" in message
    assert "PAIR: EUR/USD OTC" in message
    assert "DIRECTION: BUY" in message
    assert "72.0%" in message
    assert "12:01:00 UTC" in message
    assert "12:16:00 UTC" in message
    assert "RECORD: #42" in message


def test_scheduled_signal_is_suppressed_after_entry_window(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime.now(timezone.utc) - timedelta(minutes=3)
    assert bot.format_signal([{
        "prediction_id": 10, "pair": "EURUSD_otc", "close_time": close_time,
        "directional_forecast": "SELL", "forecast_confidence": 0.6,
    }], scheduled=True) == ""


def test_wait_and_no_signal_are_valid_canonical_directions(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    for direction in ("WAIT", "NO SIGNAL"):
        message = bot.format_signal([{
            "prediction_id": 11, "pair": "EURUSD_otc", "close_time": close_time,
            "directional_forecast": direction,
        }])
        assert f"DIRECTION: {direction}" in message


def test_best_prediction_uses_latest_canonical_record(tmp_path):
    bot = make_bot(tmp_path)
    older = datetime(2027, 1, 1, 11, 45, tzinfo=timezone.utc)
    newer = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
    result = bot.best_prediction([
        {"prediction_id": 1, "close_time": older, "forecast_confidence": 0.9},
        {"prediction_id": 2, "close_time": newer, "forecast_confidence": 0.4},
    ])
    assert result["prediction_id"] == 2


def test_start_registers_chat_and_reports_canonical_mode(tmp_path):
    bot = make_bot(tmp_path)
    bot.canonical_api = ""
    client = FakeTelegramClient()
    asyncio.run(bot.handle_update(client, {"message": {"chat": {"id": 123}, "text": "/start"}}))
    assert bot.state("owner_chat_id") == "123"
    assert any("delivery client is activated" in m for m in client.messages)
    assert any("canonical status" in m.lower() or "not configured" in m.lower() for m in client.messages)


class FakeTelegramClient:
    def __init__(self):
        self.messages = []
    async def post(self, url, json):
        self.messages.append(json["text"])
        class Response:
            def raise_for_status(self): pass
            def json(self): return {"ok": True}
        return Response()


def test_transport_loggers_are_disabled_to_protect_telegram_token():
    assert logging.getLogger("httpx").disabled is True
    assert logging.getLogger("httpcore").disabled is True


def test_safe_telegram_error_reports_status_without_leaking_bot_token():
    request = httpx.Request("GET", "https://api.telegram.org/botTOP_SECRET_TOKEN/getUpdates")
    response = httpx.Response(409, request=request, headers={"Retry-After": "3"})
    error = httpx.HTTPStatusError("conflict", request=request, response=response)
    summary = _safe_telegram_error(error)
    assert "status=409" in summary
    assert "retry_after=3" in summary
    assert "TOP_SECRET_TOKEN" not in summary
    assert "api.telegram.org" not in summary


def test_safe_telegram_error_classifies_timeouts():
    error = httpx.ReadTimeout("read timed out")
    summary = _safe_telegram_error(error)
    assert summary.startswith("ReadTimeout")
    assert "timed out" in summary

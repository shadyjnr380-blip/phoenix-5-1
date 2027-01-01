from __future__ import annotations

import asyncio
import httpx
import logging
import sqlite3
from datetime import datetime, timedelta, timezone

import pandas as pd

from phoenix3.telegram_bot import PhoenixTelegramBot, _safe_telegram_error
from phoenix3.itick_collector import _metric_snapshot
from phoenix3.learning import LearningStore


class FakeCollector:
    def __init__(self, frame):
        self.frame = frame

    def load_m1(self, pair):
        return self.frame

    def load_m15(self, pair):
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
    bot.learning = LearningStore(bot.db_path)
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


def test_format_signal_keeps_directional_buy_when_qualified_gate_is_wait(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    result = bot.format_signal([{
        "pair": "EURUSD", "close_time": close_time,
        "directional_forecast": "BUY", "qualified_signal": "WAIT",
        "forecast_confidence": 0.61, "consensus_agreement_pct": 67,
        "historical_directional_accuracy_pct": 53.2,
        "historical_directional_wins": 1061,
        "historical_directional_losses": 965,
        "historical_directional_ties": 27,
    }])
    assert "DIRECTION: BUY" in result
    assert "HISTORICAL DIRECTIONAL ACCURACY: 53.2%" in result
    assert "QUALIFIED" not in result
    assert "DIRECTION: WAIT" not in result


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
            "FROM phoenix3_forecast_results_v2"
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



def test_format_signal_displays_historical_directional_accuracy(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    result = bot.format_signal([{
        "pair": "EURUSD", "close_time": close_time,
        "directional_forecast": "BUY", "qualified_signal": "BUY",
        "forecast_confidence": 0.75, "consensus_agreement_pct": 90,
        "historical_directional_accuracy_pct": 64.2,
        "historical_directional_wins": 80, "historical_directional_losses": 45,
        "historical_directional_ties": 2,
    }])
    assert "DIRECTION: BUY" in result
    assert "HISTORICAL DIRECTIONAL ACCURACY: 64.2%" in result
    assert f"ENTRY: {(close_time + timedelta(minutes=1)):%H:%M UTC}" in result
    assert f"EXPIRY: {(close_time + timedelta(minutes=16)):%H:%M UTC}" in result
    assert "MODEL DIRECTIONAL CONFIDENCE: 75.0%" in result



def test_scheduled_signal_sends_direction_even_when_qualified_gate_is_wait(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    base = {
        "pair": "EURUSD", "close_time": close_time,
        "directional_forecast": "SELL", "qualified_signal": "WAIT",
        "forecast_confidence": 0.60, "consensus_agreement_pct": 75,
        "historical_directional_accuracy_pct": 53.0,
        "historical_directional_wins": 53, "historical_directional_losses": 47,
        "historical_directional_ties": 0,
    }
    message = bot.format_signal([base], scheduled=True, now=close_time + timedelta(seconds=1))
    assert "DIRECTION: SELL" in message
    assert "HISTORICAL DIRECTIONAL ACCURACY: 53.0%" in message


def test_scheduled_signal_is_suppressed_after_entry_has_started(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime(2026, 12, 31, 21, 15, tzinfo=timezone.utc)
    entry_time = close_time + timedelta(minutes=1)
    message = bot.format_signal([{
        "pair": "EURUSD", "close_time": close_time,
        "directional_forecast": "SELL", "qualified_signal": "WAIT",
        "forecast_confidence": 0.553, "consensus_agreement_pct": 100,
    }], scheduled=True, now=entry_time + timedelta(minutes=2, seconds=45))
    assert message == ""


def test_best_prediction_selects_strongest_directional_forecast(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    results = [
        {"pair": "EURUSD", "close_time": close_time, "directional_forecast": "BUY",
         "forecast_confidence": 0.71, "consensus_agreement_pct": 80},
        {"pair": "GBPUSD", "close_time": close_time, "directional_forecast": "SELL",
         "forecast_confidence": 0.65, "consensus_agreement_pct": 100},
    ]
    assert bot.best_prediction(results)["pair"] == "EURUSD"



def test_live_forecasts_are_recorded_in_learning_ledger(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    bot.record_learning_forecasts([{
        "pair": "EURUSD", "close_time": close_time, "model_version": "4.1:testhash",
        "p_sell": 0.1, "p_wait": 0.2, "p_buy": 0.7,
        "directional_forecast": "BUY", "qualified_signal": "WAIT",
        "data_integrity": {"healthy": True, "flags": []},
    }])
    with bot.learning.connect() as db:
        row = db.execute("SELECT pair,signal,model_version,p_buy FROM forecasts").fetchone()
    assert row == ("EURUSD", "BUY", "4.1:testhash", 0.7)


def test_learning_ledger_settles_verified_m1_outcome(tmp_path):
    now = datetime.now(timezone.utc)
    close_time = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0) - timedelta(minutes=30)
    entry_time = close_time + timedelta(minutes=1)
    times = [entry_time + timedelta(minutes=i) for i in range(15)]
    frame = pd.DataFrame(
        {"open": [1.1000] * 15, "close": [1.1000] * 14 + [1.1010]},
        index=pd.DatetimeIndex(times),
    )
    bot = make_bot(tmp_path, frame)
    bot.record_learning_forecasts([{
        "pair": "EURUSD", "close_time": close_time, "model_version": "4.1:testhash",
        "p_sell": 0.1, "p_wait": 0.2, "p_buy": 0.7,
        "directional_forecast": "BUY", "qualified_signal": "WAIT",
        "data_integrity": {"healthy": True, "flags": []},
    }])
    assert bot.settle_learning_forecasts() == 1
    metrics = bot.learning.recent_performance("EURUSD", "4.1:testhash")
    assert metrics["resolved"] == 1
    assert metrics["accuracy"] == 1.0



def test_same_candle_forecasts_for_two_pairs_settle_independently(tmp_path):
    close_time = datetime.now(timezone.utc).replace(second=0, microsecond=0) - timedelta(minutes=20)
    entry_time = close_time + timedelta(minutes=1)
    times = [entry_time + timedelta(minutes=i) for i in range(15)]
    frame = pd.DataFrame(
        {"open": [1.1000] * 15, "close": [1.1000] * 14 + [1.1010]},
        index=pd.DatetimeIndex(times),
    )
    bot = make_bot(tmp_path, frame)
    for pair, direction in (("EURUSD", "BUY"), ("GBPUSD", "SELL")):
        bot.record_forecast({
            "pair": pair, "close_time": close_time,
            "directional_forecast": direction, "qualified_signal": "WAIT",
        })

    with bot.connect() as db:
        rows = db.execute(
            "SELECT pair,direction FROM phoenix3_forecast_results_v2 ORDER BY pair"
        ).fetchall()
    assert rows == [("EURUSD", "BUY"), ("GBPUSD", "SELL")]

    client = FakeTelegramClient()
    asyncio.run(bot.settle_due_forecasts(client, 123))
    with bot.connect() as db:
        rows = db.execute(
            "SELECT pair,direction,forced_result FROM phoenix3_forecast_results_v2 ORDER BY pair"
        ).fetchall()
    assert rows == [("EURUSD", "BUY", "WIN"), ("GBPUSD", "SELL", "LOSS")]
    assert len(client.messages) == 2
    assert any("Pair: EURUSD" in message and "Forecast candle:" in message for message in client.messages)
    assert any("Pair: GBPUSD" in message and "Forecast candle:" in message for message in client.messages)
    assert "Settled: 2 | Pending: 0" in bot.results_text()


def test_scheduled_signal_requires_at_least_30_seconds_entry_lead(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
    base = {
        "pair": "GBPUSD", "close_time": close_time,
        "directional_forecast": "SELL", "qualified_signal": "SELL",
        "validated_win_rate_pct": 62.0,
    }
    assert bot.format_signal([base], scheduled=True,
        now=close_time + timedelta(seconds=30))  # exactly 30 seconds remains
    assert bot.format_signal([base], scheduled=True,
        now=close_time + timedelta(seconds=30, milliseconds=1)) == ""


def test_forecast_delivery_time_and_entry_delay_are_audited(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
    entry_time = close_time + timedelta(minutes=1)
    accepted_at = entry_time + timedelta(seconds=7, milliseconds=500)
    bot.record_forecast({
        "pair": "GBPUSD", "close_time": close_time,
        "directional_forecast": "SELL", "qualified_signal": "WAIT",
    }, delivered_at=accepted_at)
    with bot.connect() as db:
        row = db.execute(
            "SELECT telegram_accepted_at,entry_delay_seconds FROM phoenix3_forecast_results_v2"
        ).fetchone()
    assert row[0] == accepted_at.isoformat()
    assert row[1] == 7.5


def test_verified_outcomes_trigger_and_persist_adaptive_weight_proposal(tmp_path):
    start = datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc)
    count = 100
    outcomes = [1] * 70 + [-1] * 30
    predictions = []
    index = pd.date_range(start + timedelta(minutes=1),
                          start + timedelta(minutes=15*count), freq="min")
    frame = pd.DataFrame(
        {"open": [1.1000] * len(index), "close": [1.1000] * len(index)},
        index=index,
    )
    for i, outcome in enumerate(outcomes):
        candle = start + timedelta(minutes=15*i)
        entry = candle + timedelta(minutes=1)
        expiry_bar = entry + timedelta(minutes=14)
        frame.loc[expiry_bar, "close"] = 1.1010 if outcome == 1 else 1.0990
        predictions.append({
            "pair": "EURUSD", "close_time": candle, "model_version": "v-test",
            "p_sell": 0.2, "p_wait": 0.1, "p_buy": 0.7,
            "directional_forecast": "BUY", "qualified_signal": "WAIT",
            "data_integrity": {"healthy": True, "flags": []},
            "ensemble_member_probabilities": {
                "good": [0.05, 0.05, 0.90],
                "bad": [0.90, 0.05, 0.05],
            },
        })
    bot = make_bot(tmp_path, frame)
    bot.record_learning_forecasts(predictions)
    assert bot.settle_learning_forecasts() == count
    with bot.learning.connect() as db:
        row = db.execute(
            "SELECT sample_size,proposal_json,status FROM adaptive_weight_proposals"
        ).fetchone()
    assert row is not None
    assert row[0] == count
    assert row[2] == "PROPOSED_NOT_APPLIED"
    proposal = __import__("json").loads(row[1])
    assert proposal["adapted"] is True
    assert proposal["weights"]["good"] > proposal["weights"]["bad"]

def test_availability_status_explains_missing_model_and_data(tmp_path, monkeypatch):
    bot = make_bot(tmp_path)
    monkeypatch.setattr("phoenix3.telegram_bot.PAIRS", ("EURUSD",))
    message = bot.availability_status_text()
    assert "PREDICTION STATUS" in message
    assert "model report not found" in message
    assert "BUY/SELL forecast" in message


def test_start_registers_chat_and_reports_processing_status(tmp_path, monkeypatch):
    bot = make_bot(tmp_path)
    monkeypatch.setattr("phoenix3.telegram_bot.PAIRS", ("EURUSD",))
    client = FakeTelegramClient()
    asyncio.run(bot.handle_update(client, {
        "message": {"chat": {"id": 123}, "text": "/start"}
    }))
    assert bot.state("owner_chat_id") == "123"
    assert any("activated" in message.lower() for message in client.messages)
    assert any("model report not found" in message for message in client.messages)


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



def test_telegram_labels_empirical_confidence_and_uncalibrated_scores(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    calibrated = bot.format_signal([{
        "pair": "EURUSD", "close_time": close_time,
        "directional_forecast": "BUY", "forecast_confidence": 0.71,
        "forecast_confidence_type": "CALIBRATED_DIRECTIONAL_HIT_RATE_ESTIMATE",
        "consensus_agreement_pct": 100,
    }])
    assert "CALIBRATED DIRECTIONAL HIT-RATE ESTIMATE: 71.0%" in calibrated

    uncalibrated = bot.format_signal([{
        "pair": "GBPUSD", "close_time": close_time,
        "directional_forecast": "SELL", "forecast_confidence": 0.61,
        "forecast_confidence_type": "UNCALIBRATED_RELATIVE_DIRECTIONAL_SCORE",
        "consensus_agreement_pct": 100,
    }])
    assert "RELATIVE DIRECTIONAL SCORE (NOT WIN PROBABILITY): 61.0%" in uncalibrated


def test_format_signal_blocks_stale_market_data(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    result = bot.format_signal([{
        "pair": "EURUSD", "close_time": close_time,
        "directional_forecast": "BUY", "qualified_signal": "BUY",
        "forecast_confidence": 0.75, "consensus_agreement_pct": 90,
        "data_integrity": {"healthy": False,
                           "flags": [{"code": "M1_STALE_LATEST_CANDLE"}]},
    }])
    assert "FORECAST BLOCKED" in result
    assert "DIRECTION: BUY" not in result
    assert "M1_STALE_LATEST_CANDLE" in result


def test_scheduled_signal_suppressed_when_market_data_is_unhealthy(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    result = bot.format_signal([{
        "pair": "EURUSD", "close_time": close_time,
        "directional_forecast": "SELL", "qualified_signal": "SELL",
        "data_integrity": {"healthy": False,
                           "flags": [{"code": "STALE_LATEST_CANDLE"}]},
    }], scheduled=True, now=close_time)
    assert result == ""


def test_learning_ledger_skips_forecasts_with_unhealthy_market_data(tmp_path):
    bot = make_bot(tmp_path)
    bot.record_learning_forecasts([{
        "pair": "EURUSD", "close_time": datetime.now(timezone.utc),
        "model_version": "test", "p_sell": 0.1, "p_wait": 0.1, "p_buy": 0.8,
        "data_integrity": {"healthy": False, "flags": [{"code": "M1_STALE_LATEST_CANDLE"}]},
    }])
    with bot.learning.connect() as db:
        count = db.execute("SELECT COUNT(*) FROM forecasts").fetchone()[0]
    assert count == 0


def test_condition_diagnostics_text_explains_insufficient_samples(tmp_path):
    bot = make_bot(tmp_path)
    close_time = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    bot.predictions = lambda: [{
        "pair": "EURUSD", "model_version": "v-test",
        "close_time": close_time, "directional_forecast": "BUY",
        "forecast_confidence": 0.6, "data_integrity": {"healthy": True, "flags": []},
    }]
    text = bot.condition_diagnostics_text()
    assert "VERIFIED CONDITION DIAGNOSTICS" in text
    assert "No condition-level outcomes recorded yet." in text
    assert "Only verified outcomes are counted" in text

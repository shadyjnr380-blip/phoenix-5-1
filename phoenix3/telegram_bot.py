from __future__ import annotations

import asyncio
import logging
import math
import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pandas as pd

from .biquote_collector import PAIRS
from .itick_collector import ItickCollector, MODEL_FEED_TYPE
from .learning import LearningStore

log = logging.getLogger("phoenix3.telegram")


def _safe_telegram_error(exc):
    """Summarize Telegram transport failures without ever logging token-bearing URLs."""
    if isinstance(exc, httpx.HTTPStatusError):
        response = exc.response
        retry_after = response.headers.get("Retry-After")
        suffix = f" retry_after={retry_after}" if retry_after else ""
        return f"HTTPStatusError status={response.status_code}{suffix}"
    if isinstance(exc, httpx.TimeoutException):
        return f"{type(exc).__name__} (Telegram request timed out)"
    return type(exc).__name__
# Telegram API URLs contain the bot token. Disable transport request logging
# entirely: setting WARNING alone proved insufficient in the deployed runtime.
for _transport_logger in ("httpx", "httpcore"):
    _logger = logging.getLogger(_transport_logger)
    _logger.disabled = True
    _logger.propagate = False


class PhoenixTelegramBot:
    """Private, paper-only Telegram alerts. First /start claims the bot chat."""

    def __init__(self):
        self.token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not self.token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured")
        # Telegram is a delivery client only: it reads the canonical PHOENIX 3.0 PRO journal.
        # No local model or alternate market-data feed is used as a fallback.
        self.canonical_api = os.environ.get("PHOENIX_CANONICAL_API_URL", "").strip().rstrip("/")
        self.canonical_token = os.environ.get("PHOENIX_CANONICAL_API_TOKEN", os.environ.get("ENGINE30_CONTROL_TOKEN", "")).strip()
        self.db_path = Path(os.environ.get("PHOENIX_DB_PATH", "/data/phoenix_biquote.sqlite3"))
        self.collector = ItickCollector(db_path=self.db_path)
        self.learning = LearningStore(self.db_path)
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS phoenix3_telegram_state (
                key TEXT PRIMARY KEY, value TEXT NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS phoenix3_forecast_results (
                signal_candle TEXT PRIMARY KEY, pair TEXT NOT NULL,
                direction TEXT NOT NULL, qualified_direction TEXT NOT NULL,
                entry_time TEXT NOT NULL, expiry_time TEXT NOT NULL,
                entry_price REAL, exit_price REAL,
                forced_result TEXT, qualified_result TEXT,
                settled_at TEXT, notified_at TEXT
            )""")
        self.ensure_forecast_results_v2()

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db_path, timeout=30)
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def state(self, key):
        with self.connect() as db:
            row = db.execute(
                "SELECT value FROM phoenix3_telegram_state WHERE key=?", (key,)
            ).fetchone()
        return row[0] if row else None

    def set_state(self, key, value):
        with self.connect() as db:
            db.execute(
                """INSERT INTO phoenix3_telegram_state(key,value) VALUES(?,?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value""",
                (key, str(value)),
            )

    def api_url(self, method):
        return f"https://api.telegram.org/bot{self.token}/{method}"

    async def send(self, client, chat_id, message):
        response = await client.post(
            self.api_url("sendMessage"),
            json={"chat_id": chat_id, "text": message, "disable_web_page_preview": True},
        )
        response.raise_for_status()
        payload = response.json()
        if not payload.get("ok"):
            raise RuntimeError(f"Telegram sendMessage rejected error_code={payload.get('error_code')}")

    def predictions(self):
        """Read only canonical journal records; never infer inside the Telegram process."""
        if not self.canonical_api or not self.canonical_token:
            return []
        response = httpx.get(
            f"{self.canonical_api}/api/predictions",
            headers={"Authorization": f"Bearer {self.canonical_token}"},
            timeout=8.0,
        )
        response.raise_for_status()
        payload = response.json()
        results = []
        for row in payload.get("items", []):
            if row.get("symbol") != "EURUSD_otc" or row.get("source") != "Pocket Option EUR/USD OTC":
                continue
            direction = str(row.get("direction", "")).upper()
            if direction not in ("BUY", "SELL", "WAIT", "NO SIGNAL"):
                continue
            created = datetime.fromisoformat(str(row["created_at"]).replace("Z", "+00:00"))
            if created.tzinfo is None:
                raise ValueError("Canonical prediction timestamp is missing its timezone.")
            confidence = row.get("confidence")
            results.append({
                "prediction_id": int(row["id"]),
                "pair": "EURUSD_otc",
                "close_time": created.astimezone(timezone.utc),
                "directional_forecast": direction,
                "forecast_confidence": float(confidence) if confidence is not None else float("nan"),
                "forecast_confidence_type": "MODEL_DIRECTIONAL_CONFIDENCE",
                "entry_price": row.get("entry_price"),
                "expiry_at": row.get("expiry_at"),
                "outcome": row.get("outcome", "PENDING"),
                "model_version": "canonical-phoenix-3-0-pro",
                "data_integrity": {"healthy": True, "source": row.get("source")},
            })
        return results

    @staticmethod
    def best_prediction(results):
        if not results:
            return None
        latest = max(x["close_time"] for x in results)
        same_bar = [x for x in results if x["close_time"] == latest]
        return max(
            same_bar,
            key=lambda x: (
                float(x.get("forecast_confidence", 0.0)),
                float(x.get("consensus_agreement_pct", 0.0)),
                float(x.get("directional_edge", 0.0)),
            ),
        )

    def format_signal(self, results, scheduled=False, now=None):
        if not results:
            return ("PHOENIX 3.0 PRO • NO CANONICAL FORECAST\\n"
                    "The shared Pocket Option EUR/USD OTC prediction journal has no eligible record. "
                    "No alternate feed or local model is used.")
        best = self.best_prediction(results)
        if best is None:
            return "PHOENIX 3.0 PRO • NO SIGNAL"
        close_time = best["close_time"]
        entry = close_time + timedelta(seconds=60)
        expiry = entry + timedelta(minutes=15)
        now = now or datetime.now(timezone.utc)
        if scheduled and (entry - now).total_seconds() < 30:
            return ""
        signal = str(best.get("directional_forecast", "NO SIGNAL")).upper()
        if signal not in ("BUY", "SELL", "WAIT", "NO SIGNAL"):
            return "PHOENIX 3.0 PRO • NO SIGNAL\\nUnrecognised canonical direction; blocked."
        confidence = best.get("forecast_confidence")
        confidence_line = (
            f"DIRECTIONAL CONFIDENCE: {float(confidence) * 100:.1f}% (model score; not a guaranteed win probability)"
            if confidence is not None and math.isfinite(float(confidence))
            else "DIRECTIONAL CONFIDENCE: not available"
        )
        entry_price = best.get("entry_price")
        entry_line = f"REFERENCE ENTRY: {float(entry_price):.6f}" if entry_price is not None else "REFERENCE ENTRY: awaiting scheduled M1 open"
        return (
            "PHOENIX 3.0 PRO • PAPER FORECAST\\n"
            "PAIR: EUR/USD OTC\\n"
            f"DIRECTION: {signal}\\n"
            "SOURCE: authenticated Pocket Option OTC feed via canonical brain\\n"
            f"{confidence_line}\\n"
            f"{entry_line}\\n"
            f"ENTRY: {entry.strftime('%H:%M:%S UTC')}\\n"
            f"EXPIRY: {expiry.strftime('%H:%M:%S UTC')}\\n"
            f"RECORD: #{best.get('prediction_id', 'unknown')}\\n"
            "Dashboard and Telegram share this same journal record. Paper/demo only."
        )

    def record_learning_forecasts(self, predictions):
        # Learning and outcome recording belong to the canonical backend, not Telegram.
        return 0

    def settle_learning_forecasts(self):
        # Telegram must never settle from its former iTick database.
        return 0

    def ensure_forecast_results_v2(self):
        """Use pair+candle identity so simultaneous FX pairs cannot overwrite each other."""
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS phoenix3_forecast_results_v2 (
                signal_candle TEXT NOT NULL, pair TEXT NOT NULL,
                direction TEXT NOT NULL, qualified_direction TEXT NOT NULL,
                entry_time TEXT NOT NULL, expiry_time TEXT NOT NULL,
                entry_price REAL, exit_price REAL,
                forced_result TEXT, qualified_result TEXT,
                settled_at TEXT, notified_at TEXT,
                telegram_accepted_at TEXT, entry_delay_seconds REAL,
                PRIMARY KEY(signal_candle, pair)
            )""")
            columns = {row[1] for row in db.execute("PRAGMA table_info(phoenix3_forecast_results_v2)")}
            if "telegram_accepted_at" not in columns:
                db.execute("ALTER TABLE phoenix3_forecast_results_v2 ADD COLUMN telegram_accepted_at TEXT")
            if "entry_delay_seconds" not in columns:
                db.execute("ALTER TABLE phoenix3_forecast_results_v2 ADD COLUMN entry_delay_seconds REAL")
            # Preserve legacy records while moving all new writes to the composite key.
            db.execute("""INSERT OR IGNORE INTO phoenix3_forecast_results_v2
                (signal_candle,pair,direction,qualified_direction,entry_time,expiry_time,
                 entry_price,exit_price,forced_result,qualified_result,settled_at,notified_at)
                SELECT signal_candle,pair,direction,qualified_direction,entry_time,expiry_time,
                       entry_price,exit_price,forced_result,qualified_result,settled_at,notified_at
                FROM phoenix3_forecast_results""")

    def record_forecast(self, prediction, delivered_at=None):
        self.ensure_forecast_results_v2()
        close_time = prediction["close_time"]
        entry_time = close_time + timedelta(seconds=60)
        expiry_time = entry_time + timedelta(minutes=15)
        accepted = delivered_at or datetime.now(timezone.utc)
        if accepted.tzinfo is None:
            raise ValueError("Telegram acceptance time must include a timezone")
        accepted = accepted.astimezone(timezone.utc)
        delay_seconds = (accepted - entry_time).total_seconds()
        with self.connect() as db:
            db.execute(
                """INSERT OR IGNORE INTO phoenix3_forecast_results_v2
                (signal_candle,pair,direction,qualified_direction,entry_time,expiry_time,
                 telegram_accepted_at,entry_delay_seconds)
                VALUES(?,?,?,?,?,?,?,?)""",
                (close_time.isoformat(), prediction["pair"],
                 str(prediction.get("directional_forecast", "WAIT")).upper(),
                 str(prediction.get("qualified_signal", "WAIT")).upper(),
                 entry_time.isoformat(), expiry_time.isoformat(),
                 accepted.isoformat(), float(delay_seconds)),
            )

    def results_text(self):
        predictions = sorted(self.predictions(), key=lambda item: item["close_time"], reverse=True)
        lines = ["PHOENIX 3.0 PRO • SHARED PAPER JOURNAL"]
        if not predictions:
            return "\\n".join(lines + ["No canonical Pocket Option OTC records are available."])
        for item in predictions[:15]:
            lines.append(
                f"#{item['prediction_id']} {item['directional_forecast']} — "
                f"{item.get('outcome', 'PENDING')} — {item['close_time'].strftime('%Y-%m-%d %H:%M UTC')}"
            )
        lines.append("Results are read from the same backend journal used by the dashboard.")
        return "\\n".join(lines)

    async def settle_due_forecasts(self, client, chat_id):
        # Canonical backend owns settlement and sends one immutable outcome record.
        return 0

    def condition_diagnostics_text(self):
        return ("PHOENIX 3.0 PRO • DAILY REVIEW\\n"
                "Condition diagnostics are generated by the canonical backend review service. "
                "Telegram does not calculate a separate model or performance report.")

    def availability_status_text(self):
        if not self.canonical_api or not self.canonical_token:
            return ("PHOENIX 3.0 PRO • CONNECTION REQUIRED\\n"
                    "The Telegram delivery client is not configured with the canonical API. "
                    "No iTick or alternate-feed fallback is permitted.")
        try:
            response = httpx.get(
                f"{self.canonical_api}/api/status",
                headers={"Authorization": f"Bearer {self.canonical_token}"},
                timeout=8.0,
            )
            response.raise_for_status()
            state = response.json()
            feed = state.get("feed", {})
            signals = state.get("signals", {})
            return (
                "PHOENIX 3.0 PRO • CANONICAL STATUS\\n"
                f"Pocket Option feed: {feed.get('status', 'UNKNOWN')}\\n"
                f"Signal worker: {signals.get('status', 'UNKNOWN')}\\n"
                f"Detail: {feed.get('detail', 'No detail')}\\n"
                "Telegram is a delivery client only; it does not run an independent predictor."
            )
        except Exception as exc:
            return f"PHOENIX 3.0 PRO • CANONICAL API UNAVAILABLE\\n{type(exc).__name__}; no fallback feed is used."

    def status_text(self):
        return self.availability_status_text() + "\\n" + self.results_text().splitlines()[0]

    async def handle_update(self, client, update):
        message = update.get("message") or update.get("edited_message") or {}
        chat = message.get("chat") or {}
        chat_id = chat.get("id")
        text = (message.get("text") or "").strip()
        if not chat_id or not text:
            return
        owner = self.state("owner_chat_id")
        if owner is None:
            if text.split()[0].lower() != "/start":
                return
            self.set_state("owner_chat_id", chat_id)
            owner = str(chat_id)
            await self.send(
                client, chat_id,
                "PHOENIX 3 is activated. This chat is now the private alert destination. "
                "I am checking the market feed and prediction models now. Alerts are paper/manual only."
            )
            await self.send(client, chat_id, self.availability_status_text())
            log.info("Telegram private destination registered")
            return
        if str(chat_id) != str(owner):
            return
        command = text.split()[0].split("@")[0].lower()
        if command == "/start":
            await self.send(client, chat_id, "PHOENIX 3 is active. Checking market data and models now.")
            await self.send(client, chat_id, self.availability_status_text())
        elif command == "/help":
            await self.send(client, chat_id, "Commands: /start — activate/check service; /status — feed and model status; /last — latest forecast; /results — settled paper outcomes; /diagnostics — verified win/loss patterns by market condition. PHOENIX 3 scans automatically after activation and sends BUY/SELL forecasts when valid data is ready.")
        elif command == "/status":
            await self.send(client, chat_id, self.status_text())
        elif command == "/last":
            await self.send(client, chat_id, self.format_signal(self.predictions()))
        elif command == "/results":
            await self.send(client, chat_id, self.results_text())
        elif command == "/diagnostics":
            await self.send(client, chat_id, self.condition_diagnostics_text())
        else:
            await self.send(client, chat_id, "Unknown command. Send /help.")

    async def run(self):
        offset = int(self.state("update_offset") or "0")
        last_sent = self.state("last_signal_candle")
        last_status_notice = None
        async with httpx.AsyncClient(timeout=35.0) as client:
            # Check bot identity without logging the token or request URL.
            me = await client.get(self.api_url("getMe"), timeout=15.0)
            me.raise_for_status()
            if not me.json().get("ok"):
                raise RuntimeError("Telegram bot authentication failed")
            log.info("Telegram bot authentication passed")
            while True:
                try:
                    response = await client.get(
                        self.api_url("getUpdates"),
                        params={"offset": offset, "timeout": 5, "allowed_updates": '["message"]'},
                        timeout=12.0,
                    )
                    response.raise_for_status()
                    payload = response.json()
                    if not payload.get("ok"):
                        raise RuntimeError(f"Telegram getUpdates rejected error_code={payload.get('error_code')}")
                    for update in payload.get("result", []):
                        offset = max(offset, int(update["update_id"]) + 1)
                        await self.handle_update(client, update)
                        self.set_state("update_offset", offset)
                    owner = self.state("owner_chat_id")
                            results = self.predictions()
                    if results:
                        last_status_notice = None
                        if owner:
                            best = self.best_prediction(results)
                            latest = best["close_time"]
                            candle_key = str(best.get("prediction_id") or latest.isoformat())
                            if candle_key != last_sent:
                                message = self.format_signal(results, scheduled=True)
                                if message:
                                    await self.send(client, owner, message)
                                    last_sent = candle_key
                                    self.set_state("last_signal_candle", candle_key)
                    elif owner:
                        status = self.availability_status_text()
                        if status != last_status_notice:
                            await self.send(client, owner, status)
                            last_status_notice = status
                except Exception as exc:
                    # Do not log request URLs: they contain the bot token.
                    log.warning("Telegram polling/send attempt failed: %s", _safe_telegram_error(exc))
                    owner = self.state("owner_chat_id")
                    error_notice = (
                        f"PHOENIX 3 • PROCESSING ERROR\\n"
                        f"Prediction check failed ({type(exc).__name__}). "
                        "The bot is retrying automatically; no prediction was fabricated."
                    )
                    if owner and error_notice != last_status_notice:
                        try:
                            await self.send(client, owner, error_notice)
                            last_status_notice = error_notice
                        except Exception:
                            pass
                    await asyncio.sleep(5)
                await asyncio.sleep(1)


async def run_telegram_bot():
    try:
        bot = PhoenixTelegramBot()
        await bot.run()
    except Exception as exc:
        log.error("Telegram bot is not active: %s; market collection continues", _safe_telegram_error(exc))

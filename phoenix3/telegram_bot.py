from __future__ import annotations

import asyncio
import logging
import hashlib
import hmac
import math
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx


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
        self.canonical_token = os.environ.get("PHOENIX_CANONICAL_API_TOKEN", "").strip()
        if not self.canonical_token:
            control_token = os.environ.get("ENGINE30_CONTROL_TOKEN", "").strip()
            if control_token:
                self.canonical_token = hmac.new(
                    control_token.encode("utf-8"),
                    b"phoenix3-telegram-client-v1",
                    hashlib.sha256,
                ).hexdigest()
        self.db_path = Path(os.environ.get("PHOENIX_DB_PATH", "/data/phoenix_biquote.sqlite3"))
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS phoenix3_telegram_state (
                key TEXT PRIMARY KEY, value TEXT NOT NULL
            )""")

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

    async def heartbeat(self, client, bot_username):
        if not self.canonical_api or not self.canonical_token or not bot_username:
            return False
        response = await client.post(
            f"{self.canonical_api}/api/telegram/heartbeat",
            headers={"X-Phoenix-Telegram-Key": self.canonical_token},
            json={"bot_username": bot_username},
            timeout=15.0,
        )
        response.raise_for_status()
        return bool(response.json().get("ok"))

    async def send(self, client, chat_id, message):
        response = await client.post(
            self.api_url("sendMessage"),
            json={"chat_id": chat_id, "text": message, "disable_web_page_preview": True},
        )
        response.raise_for_status()
        payload = response.json()
        if not payload.get("ok"):
            raise RuntimeError(f"Telegram sendMessage rejected error_code={payload.get('error_code')}")

    async def notifications_enabled(self, client):
        """Fail closed: prediction delivery requires the canonical control setting to be ON."""
        if not self.canonical_api or not self.canonical_token:
            return False
        try:
            response = await client.get(
                f"{self.canonical_api}/api/telegram/notifications",
                headers={"X-Phoenix-Telegram-Key": self.canonical_token},
                timeout=8.0,
            )
            response.raise_for_status()
            payload = response.json()
            return payload.get("ok") is True and payload.get("predictions_enabled") is True
        except Exception as exc:
            log.warning("Telegram notification setting unavailable; prediction delivery paused (%s)", type(exc).__name__)
            return False

    async def set_predictions_enabled(self, client, enabled):
        """Use the private owner chat to change the shared canonical switch."""
        if not self.canonical_api or not self.canonical_token:
            return {"ok": False, "message": "Canonical API credentials are not configured."}
        response = await client.post(
            f"{self.canonical_api}/api/telegram/predictions-switch",
            headers={"X-Phoenix-Telegram-Key": self.canonical_token},
            json={"enabled": bool(enabled)},
            timeout=15.0,
        )
        response.raise_for_status()
        return response.json()

    async def predictions(self, client):
        """Read only canonical journal records; never infer inside the Telegram process."""
        if not self.canonical_api or not self.canonical_token:
            return []
        response = None
        for attempt in range(3):
            try:
                response = await client.get(
                    f"{self.canonical_api}/api/predictions",
                    headers={"X-Phoenix-Telegram-Key": self.canonical_token},
                    timeout=30.0,
                )
                response.raise_for_status()
                break
            except (httpx.TimeoutException, httpx.TransportError):
                if attempt == 2:
                    raise
                await asyncio.sleep(0.5 * (attempt + 1))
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
            return ("PHOENIX 3.0 PRO • NO CANONICAL FORECAST\n"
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
        if not scheduled and now > entry + timedelta(seconds=45):
            return (
                "PHOENIX 3.0 PRO • LAST FORECAST (EXPIRED)\n"
                "PAIR: EUR/USD OTC\n"
                f"DIRECTION: {best.get('directional_forecast', 'NO SIGNAL')}\n"
                f"Original entry: {entry.strftime('%H:%M:%S UTC')} — MISSED\n"
                f"15-minute expiry: {expiry.strftime('%H:%M:%S UTC')}\n"
                "No current entry is available from this forecast. Wait for the next completed M15 candle."
            )
        signal = str(best.get("directional_forecast", "NO SIGNAL")).upper()
        if signal not in ("BUY", "SELL", "WAIT", "NO SIGNAL"):
            return "PHOENIX 3.0 PRO • NO SIGNAL\nUnrecognised canonical direction; blocked."
        confidence = best.get("forecast_confidence")
        confidence_line = (
            f"DIRECTIONAL CONFIDENCE: {float(confidence) * 100:.1f}% (model score; not a guaranteed win probability)"
            if confidence is not None and math.isfinite(float(confidence))
            else "DIRECTIONAL CONFIDENCE: not available"
        )
        entry_price = best.get("entry_price")
        entry_line = f"REFERENCE ENTRY: {float(entry_price):.6f}" if entry_price is not None else "REFERENCE ENTRY: awaiting scheduled M1 open"
        return (
            "PHOENIX 3.0 PRO • PAPER FORECAST\n"
            "PAIR: EUR/USD OTC\n"
            f"DIRECTION: {signal}\n"
            "SOURCE: authenticated Pocket Option OTC feed via canonical brain\n"
            f"{confidence_line}\n"
            f"{entry_line}\n"
            f"ENTRY: {entry.strftime('%H:%M:%S UTC')}\n"
            f"EXPIRY: {expiry.strftime('%H:%M:%S UTC')}\n"
            f"RECORD: #{best.get('prediction_id', 'unknown')}\n"
            "Dashboard and Telegram share this same journal record. Paper/demo only."
        )

    def condition_diagnostics_text(self):
        return ("PHOENIX 3.0 PRO • DAILY REVIEW\n"
                "Condition diagnostics are generated by the canonical backend review service. "
                "Telegram does not calculate a separate model or performance report.")

    def availability_status_text(self):
        if not self.canonical_api or not self.canonical_token:
            return ("PHOENIX 3.0 PRO • CONNECTION REQUIRED\n"
                    "The Telegram delivery client is not configured with the canonical API. "
                    "No iTick or alternate-feed fallback is permitted.")
        try:
            response = httpx.get(
                f"{self.canonical_api}/api/status",
                headers={"X-Phoenix-Telegram-Key": self.canonical_token},
                timeout=8.0,
            )
            response.raise_for_status()
            state = response.json()
            feed = state.get("feed", {})
            signals = state.get("signals", {})
            return (
                "PHOENIX 3.0 PRO • CANONICAL STATUS\n"
                f"Pocket Option feed: {feed.get('status', 'UNKNOWN')}\n"
                f"Signal worker: {signals.get('status', 'UNKNOWN')}\n"
                f"Detail: {feed.get('detail', 'No detail')}\n"
                "Telegram is a delivery client only; it does not run an independent predictor."
            )
        except Exception as exc:
            return f"PHOENIX 3.0 PRO • CANONICAL API UNAVAILABLE\n{type(exc).__name__}; no fallback feed is used."

    def results_text(self):
        """Summarize settled outcomes from the canonical EUR/USD OTC journal."""
        if not self.canonical_api or not self.canonical_token:
            return "PHOENIX 3.0 PRO • RESULTS UNAVAILABLE\\nCanonical API connection is not configured."
        try:
            response = httpx.get(
                f"{self.canonical_api}/api/predictions",
                headers={"X-Phoenix-Telegram-Key": self.canonical_token},
                timeout=8.0,
            )
            response.raise_for_status()
            items = response.json().get("items", [])
            rows = [
                row for row in items
                if row.get("symbol") == "EURUSD_otc"
                and row.get("source") == "Pocket Option EUR/USD OTC"
            ]
            counts = {name: sum(str(row.get("outcome", "PENDING")).upper() == name for row in rows)
                      for name in ("PASS", "FAIL", "DRAW", "PENDING")}
            settled = counts["PASS"] + counts["FAIL"] + counts["DRAW"]
            return (
                "PHOENIX 3.0 PRO • PAPER RESULTS\\n"
                f"Settled: {settled} | PASS: {counts['PASS']} | FAIL: {counts['FAIL']} | DRAW: {counts['DRAW']}\\n"
                f"Pending: {counts['PENDING']}\\n"
                "Source: canonical Pocket Option EUR/USD OTC journal. Demo/paper only."
            )
        except Exception as exc:
            return f"PHOENIX 3.0 PRO • RESULTS UNAVAILABLE\\n{type(exc).__name__}; canonical journal could not be read."

    def status_text(self):
        return self.availability_status_text()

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
                "PHOENIX 3.0 PRO delivery client is activated. This chat is now the private alert destination. "
                "I am checking the canonical backend; this bot does not run a separate predictor. Alerts are paper/manual only."
            )
            await self.send(client, chat_id, self.availability_status_text())
            log.info("Telegram private destination registered")
            return
        if str(chat_id) != str(owner):
            return
        command = text.split()[0].split("@")[0].lower()
        if command == "/start":
            await self.send(client, chat_id, "PHOENIX 3.0 PRO delivery client is active. Reading the canonical prediction service only.")
            await self.send(client, chat_id, self.availability_status_text())
        elif command == "/help":
            await self.send(client, chat_id, "Commands: /start — activate/check service; /status — feed and model status; /predictions_on — enable canonical paper signal selection and alerts; /predictions_off — pause new signals and alerts; /last — latest forecast; /results — settled paper outcomes; /diagnostics — verified win/loss patterns by market condition. PHOENIX 3.0 PRO reads the canonical backend; it does not run a separate predictor.")
        elif command in ("/predictions_on", "/on"):
            try:
                result = await self.set_predictions_enabled(client, True)
                await self.send(client, chat_id, "PHOENIX 3.0 PRO • PREDICTIONS ON\n" + str(result.get("message", "Canonical prediction switch enabled.")) + "\nThe worker will wait for a fresh verified feed and validated model; no forced signals.")
            except Exception as exc:
                await self.send(client, chat_id, f"PHOENIX 3.0 PRO • SWITCH NOT CONFIRMED\n{type(exc).__name__}; the canonical setting may be unchanged.")
        elif command in ("/predictions_off", "/off"):
            try:
                result = await self.set_predictions_enabled(client, False)
                await self.send(client, chat_id, "PHOENIX 3.0 PRO • PREDICTIONS OFF\n" + str(result.get("message", "New signal selection and alerts paused.")))
            except Exception as exc:
                await self.send(client, chat_id, f"PHOENIX 3.0 PRO • SWITCH NOT CONFIRMED\n{type(exc).__name__}; check /status before assuming the setting changed.")
        elif command == "/status":
            await self.send(client, chat_id, self.status_text())
        elif command == "/last":
            await self.send(client, chat_id, self.format_signal(await self.predictions(client)))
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
            # This bot uses getUpdates long polling. Clear any old webhook without
            # dropping queued messages, otherwise Telegram returns HTTP 409.
            webhook = await client.post(
                self.api_url("deleteWebhook"),
                json={"drop_pending_updates": False},
                timeout=15.0,
            )
            webhook.raise_for_status()
            webhook_payload = webhook.json()
            if not webhook_payload.get("ok"):
                raise RuntimeError(
                    f"Telegram deleteWebhook rejected error_code={webhook_payload.get('error_code')}"
                )
            # Check bot identity without logging the token or request URL.
            me = await client.get(self.api_url("getMe"), timeout=15.0)
            me.raise_for_status()
            me_payload = me.json()
            if not me_payload.get("ok"):
                raise RuntimeError("Telegram bot authentication failed")
            bot_username = str((me_payload.get("result") or {}).get("username") or "")
            last_heartbeat = 0.0
            try:
                if await self.heartbeat(client, bot_username):
                    last_heartbeat = time.monotonic()
            except Exception as exc:
                log.warning("Canonical Telegram heartbeat failed: %s", _safe_telegram_error(exc))
            log.info("Telegram bot authentication passed")
            while True:
                try:
                    response = await client.get(
                        self.api_url("getUpdates"),
                        params={"offset": offset, "timeout": 10, "allowed_updates": '["message"]'},
                        timeout=25.0,
                    )
                    response.raise_for_status()
                    payload = response.json()
                    if not payload.get("ok"):
                        raise RuntimeError(f"Telegram getUpdates rejected error_code={payload.get('error_code')}")
                    for update in payload.get("result", []):
                        offset = max(offset, int(update["update_id"]) + 1)
                        await self.handle_update(client, update)
                        self.set_state("update_offset", offset)
                    if time.monotonic() - last_heartbeat >= 30.0:
                        try:
                            if await self.heartbeat(client, bot_username):
                                last_heartbeat = time.monotonic()
                        except Exception as heartbeat_exc:
                            log.warning("Canonical Telegram heartbeat retry failed: %s", _safe_telegram_error(heartbeat_exc))
                    owner = self.state("owner_chat_id")
                    notifications_on = await self.notifications_enabled(client)
                    results = await self.predictions(client)
                    if results:
                        last_status_notice = None
                        if owner and notifications_on:
                            best = self.best_prediction(results)
                            latest = best["close_time"]
                            candle_key = str(best.get("prediction_id") or latest.isoformat())
                            if candle_key != last_sent:
                                message = self.format_signal(results, scheduled=True)
                                if message:
                                    await self.send(client, owner, message)
                                    last_sent = candle_key
                                    self.set_state("last_signal_candle", candle_key)
                    # No prediction available means no proactive Telegram message.
                    # Status, offline, and processing-error notices are intentionally silent.
                except Exception as exc:
                    # Retry silently. Telegram is a prediction delivery client only;
                    # it must never send status/error messages as substitute alerts.
                    log.warning("Telegram polling/send attempt failed: %s", _safe_telegram_error(exc))
                    await asyncio.sleep(5)
                await asyncio.sleep(1)


async def run_telegram_bot():
    try:
        bot = PhoenixTelegramBot()
        await bot.run()
    except Exception as exc:
        log.error("Telegram bot is not active: %s; market collection continues", _safe_telegram_error(exc))

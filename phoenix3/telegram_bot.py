from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from .biquote_collector import PAIRS
from .itick_collector import ItickCollector, MODEL_FEED_TYPE

log = logging.getLogger("phoenix3.telegram")


class PhoenixTelegramBot:
    """Private, paper-only Telegram alerts. First /start claims the bot chat."""

    def __init__(self):
        self.token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not self.token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured")
        self.db_path = Path(os.environ.get("PHOENIX_DB_PATH", "/data/phoenix_biquote.sqlite3"))
        self.collector = ItickCollector(db_path=self.db_path)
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

    async def send(self, client, chat_id, message):
        response = await client.post(
            self.api_url("sendMessage"),
            json={"chat_id": chat_id, "text": message, "disable_web_page_preview": True},
        )
        response.raise_for_status()
        payload = response.json()
        if not payload.get("ok"):
            raise RuntimeError("Telegram sendMessage was rejected")

    def predictions(self):
        from .engine import predict_latest
        results = []
        for pair in PAIRS:
            report_path = Path("/data/phoenix3_itick_models") / f"{pair}_report.json"
            if not report_path.exists():
                continue
            m15 = self.collector.load_m15(pair)
            m1 = self.collector.load_m1(pair)
            if m15.empty or m1.empty:
                continue
            prediction = predict_latest(
                pair, m15, model_dir="/data/phoenix3_itick_models",
                expected_feed_type=MODEL_FEED_TYPE, execution_m1=m1
            )
            results.append({
                "pair": pair,
                "close_time": m15.index[-1].to_pydatetime(),
                **prediction,
            })
        return results

    def format_signal(self, results, scheduled=False):
        if not results:
            return "PHOENIX 3: no validated iTick model is ready yet. No trade signal has been issued."
        latest = max(x["close_time"] for x in results)
        same_bar = [x for x in results if x["close_time"] == latest]
        best = max(
            same_bar,
            key=lambda x: (
                float(x.get("forecast_confidence", 0.0)),
                float(x.get("consensus_agreement_pct", 0.0)),
            ),
        )
        entry = latest + timedelta(seconds=60)
        expiry = entry + timedelta(minutes=15)
        now = datetime.now(timezone.utc)
        timing = "Entry is scheduled" if now <= entry else "Scheduled entry time has passed"
        if scheduled and now > entry + timedelta(seconds=45):
            return ""
        label = best["pair"][:3] + "/" + best["pair"][3:]
        return (
            "PHOENIX 3 • PAPER FORECAST\n"
            f"Selected pair: {label}\n"
            f"Direction: {best.get('directional_forecast', 'WAIT')}\n"
            f"Qualified trade: {best.get('qualified_signal', 'WAIT')}\n"
            f"Relative confidence: {float(best.get('forecast_confidence', 0))*100:.1f}%\n"
            f"Model agreement: {float(best.get('consensus_agreement_pct', 0)):.0f}%\n"
            f"{timing}: {entry.strftime('%H:%M:%S UTC')}\n"
            f"15-minute expiry: {expiry.strftime('%H:%M:%S UTC')}\n"
            f"Completed M15 candle: {latest.strftime('%Y-%m-%d %H:%M UTC')}\n"
            "Manual/paper only • No trades are executed automatically."
        )

    def status_text(self):
        details = []
        all_ready = True
        for pair in PAIRS:
            m1 = self.collector.load_m1(pair)
            m15 = self.collector.load_m15(pair)
            report = Path("/data/phoenix3_itick_models") / f"{pair}_report.json"
            ready = report.exists()
            all_ready = all_ready and ready
            details.append(
                f"{pair}: M1={len(m1):,}, M15={len(m15):,}, model={'READY' if ready else 'not ready'}"
            )
        return (
            "PHOENIX 3 status\n"
            + "\n".join(details)
            + f"\nModels: {'both validated reports present' if all_ready else 'validation/training pending'}"
            + "\nMode: paper/manual only"
        )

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
                "PHOENIX 3 is connected. This chat is now the private alert destination. "
                "Use /status, /last or /help. Alerts are paper/manual only."
            )
            log.info("Telegram private destination registered")
            return
        if str(chat_id) != str(owner):
            return
        command = text.split()[0].split("@")[0].lower()
        if command in ("/start", "/help"):
            await self.send(client, chat_id, "Commands: /status — feed and model status; /last — latest forecast. PHOENIX 3 sends scheduled M15 paper forecasts automatically.")
        elif command == "/status":
            await self.send(client, chat_id, self.status_text())
        elif command == "/last":
            await self.send(client, chat_id, self.format_signal(self.predictions()))
        else:
            await self.send(client, chat_id, "Unknown command. Send /help.")

    async def run(self):
        offset = int(self.state("update_offset") or "0")
        last_sent = self.state("last_signal_candle")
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
                        params={"offset": offset, "timeout": 25, "allowed_updates": '["message"]'},
                        timeout=32.0,
                    )
                    response.raise_for_status()
                    payload = response.json()
                    if not payload.get("ok"):
                        raise RuntimeError("Telegram getUpdates was rejected")
                    for update in payload.get("result", []):
                        offset = max(offset, int(update["update_id"]) + 1)
                        await self.handle_update(client, update)
                        self.set_state("update_offset", offset)
                    owner = self.state("owner_chat_id")
                    if owner:
                        results = self.predictions()
                        if results:
                            latest = max(x["close_time"] for x in results)
                            candle_key = latest.isoformat()
                            if candle_key != last_sent:
                                message = self.format_signal(results, scheduled=True)
                                if message:
                                    await self.send(client, owner, message)
                                    last_sent = candle_key
                                    self.set_state("last_signal_candle", candle_key)
                except Exception as exc:
                    # Do not log request URLs: they contain the bot token.
                    log.warning("Telegram polling/send attempt failed (%s)", type(exc).__name__)
                    await asyncio.sleep(5)
                await asyncio.sleep(5)


async def run_telegram_bot():
    try:
        bot = PhoenixTelegramBot()
        await bot.run()
    except Exception as exc:
        log.error("Telegram bot is not active (%s); market collection continues", type(exc).__name__)

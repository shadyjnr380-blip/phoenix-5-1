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
        self.db_path = Path(os.environ.get("PHOENIX_DB_PATH", "/data/phoenix_biquote.sqlite3"))
        self.collector = ItickCollector(db_path=self.db_path)
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS phoenix3_telegram_state (
                key TEXT PRIMARY KEY, value TEXT NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS phoenix3_forecast_results (
                signal_candle TEXT NOT NULL, pair TEXT NOT NULL,
                direction TEXT NOT NULL, qualified_direction TEXT NOT NULL,
                entry_time TEXT NOT NULL, expiry_time TEXT NOT NULL,
                entry_price REAL, exit_price REAL,
                forced_result TEXT, qualified_result TEXT,
                settled_at TEXT, notified_at TEXT,
                PRIMARY KEY (pair, signal_candle)
            )""")
        self.ensure_forecast_schema()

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

    def ensure_forecast_schema(self):
        """Migrate legacy candle-only keys to pair+candle keys without losing results."""
        with self.connect() as db:
            info = db.execute("PRAGMA table_info(phoenix3_forecast_results)").fetchall()
            primary_key = [row[1] for row in sorted(info, key=lambda row: row[5]) if row[5]]
            if primary_key == ["pair", "signal_candle"]:
                return
            if info:
                db.execute("ALTER TABLE phoenix3_forecast_results RENAME TO phoenix3_forecast_results_legacy")
            db.execute("""CREATE TABLE phoenix3_forecast_results (
                signal_candle TEXT NOT NULL, pair TEXT NOT NULL,
                direction TEXT NOT NULL, qualified_direction TEXT NOT NULL,
                entry_time TEXT NOT NULL, expiry_time TEXT NOT NULL,
                entry_price REAL, exit_price REAL,
                forced_result TEXT, qualified_result TEXT,
                settled_at TEXT, notified_at TEXT,
                PRIMARY KEY (pair, signal_candle)
            )""")
            if info:
                db.execute("""INSERT OR IGNORE INTO phoenix3_forecast_results
                    (signal_candle,pair,direction,qualified_direction,entry_time,expiry_time,
                     entry_price,exit_price,forced_result,qualified_result,settled_at,notified_at)
                    SELECT signal_candle,pair,direction,qualified_direction,entry_time,expiry_time,
                           entry_price,exit_price,forced_result,qualified_result,settled_at,notified_at
                    FROM phoenix3_forecast_results_legacy""")
                db.execute("DROP TABLE phoenix3_forecast_results_legacy")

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
            ),
        )

    def format_signal(self, results, scheduled=False):
        if not results:
            return "PHOENIX 3: no validated iTick model is ready yet. No trade signal has been issued."
        best = self.best_prediction(results)
        if best is None:
            return "PHOENIX 3: no eligible forecast is available. No trade signal has been issued."
        latest = best["close_time"]
        entry = latest + timedelta(seconds=60)
        expiry = entry + timedelta(minutes=15)
        now = datetime.now(timezone.utc)
        timing = "Entry is scheduled" if now <= entry else "Scheduled entry time has passed"
        expired = now > entry + timedelta(seconds=45)
        if scheduled and expired:
            return ""
        label = best["pair"][:3] + "/" + best["pair"][3:]
        if expired:
            return (
                "PHOENIX 3 • LAST FORECAST (EXPIRED)\n"
                f"Selected pair: {label}\n"
                f"Direction: {best.get('directional_forecast', 'WAIT')}\n"
                f"Qualified trade: {best.get('qualified_signal', 'WAIT')}\n"
                f"Original entry: {entry.strftime('%H:%M:%S UTC')} — MISSED\n"
                f"15-minute expiry: {expiry.strftime('%H:%M:%S UTC')}\n"
                f"Completed M15 candle: {latest.strftime('%Y-%m-%d %H:%M UTC')}\n"
                "No current entry is available from this forecast. Wait for a fresh M15 forecast.\n"
                "Manual/paper only • No trades are executed automatically."
            )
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

    def record_forecast(self, prediction):
        close_time = prediction["close_time"]
        entry_time = close_time + timedelta(seconds=60)
        expiry_time = entry_time + timedelta(minutes=15)
        with self.connect() as db:
            db.execute(
                """INSERT OR IGNORE INTO phoenix3_forecast_results
                (signal_candle,pair,direction,qualified_direction,entry_time,expiry_time)
                VALUES(?,?,?,?,?,?)""",
                (close_time.isoformat(), prediction["pair"],
                 str(prediction.get("directional_forecast", "WAIT")).upper(),
                 str(prediction.get("qualified_signal", "WAIT")).upper(),
                 entry_time.isoformat(), expiry_time.isoformat()),
            )

    def results_text(self):
        with self.connect() as db:
            rows = db.execute(
                """SELECT pair,direction,qualified_direction,forced_result,qualified_result,
                entry_time,expiry_time FROM phoenix3_forecast_results
                WHERE settled_at IS NOT NULL ORDER BY expiry_time DESC LIMIT 20"""
            ).fetchall()
            totals = db.execute(
                """SELECT COUNT(*), SUM(forced_result='WIN'), SUM(forced_result='LOSS'),
                SUM(forced_result='TIE'), SUM(settled_at IS NULL)
                FROM phoenix3_forecast_results"""
            ).fetchone()
        total, wins, losses, ties, pending = totals
        lines = [
            "PHOENIX 3 • PAPER OUTCOME TRACKER",
            f"Settled: {(total or 0) - (pending or 0)} | Pending: {pending or 0}",
            f"Forced direction: {wins or 0} wins / {losses or 0} losses / {ties or 0} ties",
        ]
        for pair, direction, qualified, forced, qualified_result, entry, expiry in rows:
            lines.append(
                f"{pair} {direction} — forced: {forced}; qualified: "
                f"{qualified} ({qualified_result or 'WAIT'}); expiry {expiry[11:16]} UTC"
            )
        lines.append("Outcomes use iTick indicative prices, not Pocket Option OTC settlement prices.")
        return "\n".join(lines)

    async def settle_due_forecasts(self, client, chat_id):
        now = datetime.now(timezone.utc)
        with self.connect() as db:
            due = db.execute(
                """SELECT signal_candle,pair,direction,qualified_direction,entry_time,expiry_time
                FROM phoenix3_forecast_results WHERE settled_at IS NULL AND expiry_time<=?""",
                (now.isoformat(),),
            ).fetchall()
        for candle, pair, direction, qualified, entry_text, expiry_text in due:
            entry_time = datetime.fromisoformat(entry_text)
            expiry_time = datetime.fromisoformat(expiry_text)
            m1 = self.collector.load_m1(pair)
            expiry_bar_start = entry_time + timedelta(minutes=14)
            # Only the two prices defining the 15-minute outcome are required.
            # A missing intermediate M1 candle must not leave an otherwise
            # scoreable forecast pending forever.
            if entry_time not in m1.index or expiry_bar_start not in m1.index:
                continue
            entry_price = float(m1.loc[entry_time]["open"])
            exit_price = float(m1.loc[expiry_bar_start]["close"])

            def score(side):
                if side not in ("BUY", "SELL"):
                    return "WAIT"
                signed_move = (exit_price - entry_price) * (1 if side == "BUY" else -1)
                return "WIN" if signed_move > 0 else ("LOSS" if signed_move < 0 else "TIE")

            forced_result = score(direction)
            qualified_result = score(qualified)
            with self.connect() as db:
                db.execute(
                    """UPDATE phoenix3_forecast_results SET entry_price=?,exit_price=?,
                    forced_result=?,qualified_result=?,settled_at=?
                    WHERE signal_candle=? AND pair=? AND settled_at IS NULL""",
                    (entry_price, exit_price, forced_result, qualified_result,
                     now.isoformat(), candle, pair),
                )

        # Retry result notifications if Telegram was briefly unavailable.
        with self.connect() as db:
            ready = db.execute(
                """SELECT pair,direction,qualified_direction,entry_time,expiry_time,
                entry_price,exit_price,forced_result,qualified_result,signal_candle
                FROM phoenix3_forecast_results
                WHERE settled_at IS NOT NULL AND notified_at IS NULL
                ORDER BY expiry_time LIMIT 20"""
            ).fetchall()
        for row in ready:
            pair, direction, qualified, entry, expiry, entry_price, exit_price, forced, qualified_result, candle = row
            message = (
                "PHOENIX 3 • 15-MINUTE OUTCOME\n"
                f"Pair: {pair}\nDirection: {direction}\n"
                f"Entry: {entry_price:.6f} at {entry[11:16]} UTC\n"
                f"Exit: {exit_price:.6f} at {expiry[11:16]} UTC\n"
                f"Forced-direction result: {forced}\n"
                f"Qualified trade: {qualified} — {qualified_result}\n"
                "Result uses iTick indicative M1 prices; Pocket Option OTC execution equivalence is unverified. "
                "Paper tracking only."
            )
            await self.send(client, chat_id, message)
            with self.connect() as db:
                db.execute(
                    "UPDATE phoenix3_forecast_results SET notified_at=? WHERE pair=? AND signal_candle=?",
                    (datetime.now(timezone.utc).isoformat(), pair, candle),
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
            model_detail = "model=not ready"
            if ready:
                try:
                    import json
                    summary = json.loads(report.read_text())
                    forced = summary.get("forced_direction_test", {})
                    qualified = summary.get("test", {})
                    flex = summary.get("flex_test", {})
                    model_detail = (
                        f"forced direction={forced.get('accuracy_pct_excluding_ties', 0):.1f}% "
                        f"({forced.get('wins', 0)}W/{forced.get('losses', 0)}L); "
                        f"qualified={qualified.get('signals', 0)} signals; "
                        f"experimental FLEX={flex.get('signals', 0)} signals"
                    )
                except (OSError, ValueError, TypeError):
                    model_detail = "model=report unreadable"
            details.append(
                f"{pair}: M1={len(m1):,}, M15={len(m15):,}, {model_detail}"
            )
        return (
            "PHOENIX 3 status\n"
            + "\n".join(details)
            + f"\nModels: {'both validated reports present' if all_ready else 'validation/training pending'}"
            + "\nMode: paper/manual only"
            + "\n" + self.results_text().splitlines()[1]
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
                "Use /status, /last, /results or /help. Alerts are paper/manual only."
            )
            log.info("Telegram private destination registered")
            return
        if str(chat_id) != str(owner):
            return
        command = text.split()[0].split("@")[0].lower()
        if command in ("/start", "/help"):
            await self.send(client, chat_id, "Commands: /status — feed and model status; /last — latest forecast; /results — settled paper outcomes. PHOENIX 3 sends scheduled M15 paper forecasts automatically.")
        elif command == "/status":
            await self.send(client, chat_id, self.status_text())
        elif command == "/last":
            await self.send(client, chat_id, self.format_signal(self.predictions()))
        elif command == "/results":
            await self.send(client, chat_id, self.results_text())
        else:
            await self.send(client, chat_id, "Unknown command. Send /help.")

    async def run(self):
        offset = int(self.state("update_offset") or "0")
        last_sent = self.state("last_signal_candle")
        async with httpx.AsyncClient(timeout=35.0) as client:
            # This bot uses long polling (getUpdates), not webhooks. Telegram
            # rejects getUpdates with HTTP 409 while a webhook is configured.
            # Remove any stale webhook while preserving queued updates.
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
            if not me.json().get("ok"):
                raise RuntimeError("Telegram bot authentication failed")
            log.info("Telegram bot authentication passed; long polling webhook conflict cleared")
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
                        await self.settle_due_forecasts(client, owner)
                        results = self.predictions()
                        # Track and deliver each pair independently. A single
                        # global candle key previously allowed the first pair
                        # to suppress the other pair's forecast.
                        for prediction in results:
                            pair = prediction["pair"]
                            latest = prediction["close_time"]
                            candle_key = latest.isoformat()
                            state_key = f"last_signal_candle:{pair}"
                            if candle_key == self.state(state_key):
                                continue
                            message = self.format_signal([prediction], scheduled=True)
                            if not message:
                                continue
                            self.record_forecast(prediction)
                            await self.send(client, owner, message)
                            self.set_state(state_key, candle_key)
                        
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

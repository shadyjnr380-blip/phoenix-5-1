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
            report_data = json.loads(report_path.read_text())
            macro_kwargs = {}
            if any(str(name).startswith("macro_") for name in report_data.get("features", [])):
                macro_root = Path(os.environ.get("PHOENIX_MACRO_DATA_DIR", "/data/phoenix3_macro"))
                macro_paths = {
                    "macro_releases": macro_root / f"{pair}_releases.csv",
                    "macro_policy_rates": macro_root / f"{pair}_policy_rates.csv",
                    "macro_calendar": macro_root / f"{pair}_calendar.csv",
                }
                for key, path in macro_paths.items():
                    if path.is_file():
                        macro_kwargs[key] = pd.read_csv(path)
                if not macro_kwargs:
                    log.warning("Skipping %s: model requires point-in-time macro archive files in %s", pair, macro_root)
                    continue
            prediction = predict_latest(
                pair, m15, model_dir="/data/phoenix3_itick_models",
                expected_feed_type=MODEL_FEED_TYPE, execution_m1=m1,
                **macro_kwargs
            )
            fingerprint = json.dumps(report_data.get("artifact_sha256", {}), sort_keys=True)
            model_version = str(report_data.get("version", "unknown")) + ":" + hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:16]
            forced_test = report_data.get("forced_direction_test", {})
            results.append({
                "pair": pair,
                "close_time": m15.index[-1].to_pydatetime(),
                "model_version": model_version,
                "historical_directional_accuracy_pct": forced_test.get("accuracy_pct_excluding_ties"),
                "historical_directional_wins": forced_test.get("wins"),
                "historical_directional_losses": forced_test.get("losses"),
                "historical_directional_ties": forced_test.get("ties"),
                "historical_directional_rows": forced_test.get("rows"),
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
                float(x.get("directional_edge", 0.0)),
            ),
        )

    def format_signal(self, results, scheduled=False, now=None):
        if not results:
            return "PHOENIX 3: no iTick model forecast is ready yet."
        best = self.best_prediction(results)
        if best is None:
            return "PHOENIX 3: no eligible directional forecast is available."
        latest = best["close_time"]
        entry = latest + timedelta(seconds=60)
        expiry = entry + timedelta(minutes=15)
        now = now or datetime.now(timezone.utc)
        if scheduled and (entry - now).total_seconds() < 30:
            return ""
        label = best["pair"][:3] + "/" + best["pair"][3:]
        # BUY/SELL is the forced directional forecast. The qualified trade
        # gate remains a separate research metric and must not overwrite it.
        signal = str(best.get("directional_forecast", "")).upper()
        if signal not in ("BUY", "SELL"):
            return "PHOENIX 3: directional forecast unavailable; no contradictory WAIT direction shown."
        try:
            confidence = float(best.get("forecast_confidence"))
        except (TypeError, ValueError):
            confidence = float("nan")
        try:
            historical_rate = float(best.get("historical_directional_accuracy_pct"))
        except (TypeError, ValueError):
            historical_rate = float("nan")
        sample = best.get("historical_directional_wins")
        losses = best.get("historical_directional_losses")
        ties = best.get("historical_directional_ties")
        if math.isfinite(historical_rate) and sample is not None and losses is not None:
            accuracy_line = (
                f"HISTORICAL DIRECTIONAL ACCURACY: {historical_rate:.1f}% "
                f"({int(sample)} wins / {int(losses)} losses; {int(ties or 0)} ties)"
            )
        else:
            accuracy_line = "HISTORICAL DIRECTIONAL ACCURACY: not available"
        confidence_type = str(best.get("forecast_confidence_type", "")).upper()
        if not math.isfinite(confidence):
            confidence_line = "DIRECTIONAL CONFIDENCE: unavailable"
        elif confidence_type == "CALIBRATED_DIRECTIONAL_HIT_RATE_ESTIMATE":
            confidence_line = f"CALIBRATED DIRECTIONAL HIT-RATE ESTIMATE: {confidence * 100:.1f}%"
        elif confidence_type == "UNCALIBRATED_RELATIVE_DIRECTIONAL_SCORE":
            confidence_line = f"RELATIVE DIRECTIONAL SCORE (NOT WIN PROBABILITY): {confidence * 100:.1f}%"
        else:
            confidence_line = f"MODEL DIRECTIONAL CONFIDENCE: {confidence * 100:.1f}%"
        agreement = best.get("consensus_agreement_pct")
        agreement_line = f"MODEL AGREEMENT: {float(agreement):.1f}%" if agreement is not None else "MODEL AGREEMENT: unavailable"
        data_health = best.get("data_integrity", {})
        if not data_health.get("healthy", True):
            if scheduled:
                return ""
            codes = ", ".join(flag.get("code", "UNKNOWN_DATA_ISSUE")
                              for flag in data_health.get("flags", []))
            return (
                "PHOENIX 3 • FORECAST BLOCKED\\n"
                f"PAIR: {best['pair']}\\n"
                "No actionable direction is being issued because market data failed integrity checks.\\n"
                f"DATA FLAGS: {codes or 'DATA_INTEGRITY_FAILED'}\\n"
                "Waiting for fresh, complete candles. Paper/demo only."
            )
        health_line = "DATA: healthy"
        return (
            "PHOENIX 3\n"
            f"PAIR: {label}\n"
            f"DIRECTION: {signal}\n"
            f"{accuracy_line}\n"
            f"{confidence_line}\n"
            f"{agreement_line}\n"
            f"{health_line}\n"
            f"ENTRY: {entry.strftime('%H:%M UTC')}\n"
            f"EXPIRY: {expiry.strftime('%H:%M UTC')}\n"
            "Paper/demo observation only. Historical accuracy is not a guarantee."
        )

    def record_learning_forecasts(self, predictions):
        """Append each pair's completed-candle probabilities to the immutable learning ledger."""
        for prediction in predictions:
            required = ("p_sell", "p_wait", "p_buy", "model_version")
            if not all(key in prediction for key in required):
                continue
            if not prediction.get("data_integrity", {}).get("healthy", False):
                log.warning("Learning ledger skipped pair=%s: market data integrity failed",
                            prediction.get("pair"))
                continue
            probabilities = [float(prediction["p_sell"]), float(prediction["p_wait"]), float(prediction["p_buy"])]
            class_signal = ("SELL", "WAIT", "BUY")[max(range(3), key=lambda i: probabilities[i])]
            close_time = prediction["close_time"]
            forecast_id = self.learning.record_forecast(
                pair=prediction["pair"], feed_id="ITICK_FOREX_KLINE_V1",
                candle_time=close_time.isoformat(),
                expiry_time=(close_time + timedelta(minutes=16)).isoformat(),
                probabilities=probabilities, signal=class_signal,
                model_version=prediction["model_version"],
                features={"directional_forecast": prediction.get("directional_forecast"),
                          "qualified_signal": prediction.get("qualified_signal"),
                          "market_regime": prediction.get("market_regime", "UNKNOWN"),
                          "directional_confidence": prediction.get("forecast_confidence"),
                          "directional_edge": prediction.get("directional_edge"),
                          "neutral_probability": prediction.get("neutral_probability"),
                          "consensus_agreement_pct": prediction.get("consensus_agreement_pct"),
                          "ensemble_member_probabilities": prediction.get("ensemble_member_probabilities", {})},
            )
            log.debug("Learning ledger recorded forecast_id=%s pair=%s", forecast_id, prediction["pair"])

    def settle_learning_forecasts(self):
        """Verify due outcomes from the scheduled iTick M1 entry and expiry prices."""
        settled = 0
        settled_pairs = set()
        now = datetime.now(timezone.utc)
        for forecast_id, pair, feed_id, candle_text, expiry_text in self.learning.pending(limit=500):
            candle = datetime.fromisoformat(candle_text)
            entry_time = candle + timedelta(minutes=1)
            expiry_time = datetime.fromisoformat(expiry_text)
            if expiry_time.astimezone(timezone.utc) > now:
                continue
            m1 = self.collector.load_m1(pair)
            expiry_bar_start = entry_time + timedelta(minutes=14)
            required = [entry_time + timedelta(minutes=i) for i in range(15)]
            if not all(ts in m1.index for ts in required):
                continue
            entry_price = float(m1.loc[entry_time]["open"])
            exit_price = float(m1.loc[expiry_bar_start]["close"])
            outcome = 1 if exit_price > entry_price else (-1 if exit_price < entry_price else 0)
            if self.learning.resolve_forecast(
                forecast_id, outcome, verification_source=feed_id,
                entry_time=entry_time.isoformat(), expiry_time=expiry_time.isoformat(),
                entry_price=entry_price, exit_price=exit_price,
            ):
                settled += 1
                settled_pairs.add(pair)
        # Once a new outcome matures, calculate a research-only adaptive proposal
        # from verified per-member snapshots. It is stored for review, never applied.
        for pair in sorted(settled_pairs):
            proposal = self.learning.adaptive_weight_proposal(pair, min_outcomes=100)
            if proposal.get("adapted"):
                self.learning.record_adaptive_proposal(proposal)
        return settled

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
        self.ensure_forecast_results_v2()
        with self.connect() as db:
            rows = db.execute(
                """SELECT pair,direction,qualified_direction,forced_result,qualified_result,
                entry_time,expiry_time FROM phoenix3_forecast_results_v2
                WHERE settled_at IS NOT NULL ORDER BY expiry_time DESC LIMIT 20"""
            ).fetchall()
            totals = db.execute(
                """SELECT COUNT(*), SUM(forced_result='WIN'), SUM(forced_result='LOSS'),
                SUM(forced_result='TIE'), SUM(settled_at IS NULL)
                FROM phoenix3_forecast_results_v2"""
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
        self.ensure_forecast_results_v2()
        now = datetime.now(timezone.utc)
        with self.connect() as db:
            due = db.execute(
                """SELECT signal_candle,pair,direction,qualified_direction,entry_time,expiry_time
                FROM phoenix3_forecast_results_v2 WHERE settled_at IS NULL AND expiry_time<=?""",
                (now.isoformat(),),
            ).fetchall()
        for candle, pair, direction, qualified, entry_text, expiry_text in due:
            entry_time = datetime.fromisoformat(entry_text)
            expiry_time = datetime.fromisoformat(expiry_text)
            m1 = self.collector.load_m1(pair)
            expiry_bar_start = entry_time + timedelta(minutes=14)
            required = [entry_time + timedelta(minutes=i) for i in range(15)]
            if not all(ts in m1.index for ts in required):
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
                    """UPDATE phoenix3_forecast_results_v2 SET entry_price=?,exit_price=?,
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
                FROM phoenix3_forecast_results_v2
                WHERE settled_at IS NOT NULL AND notified_at IS NULL
                ORDER BY expiry_time LIMIT 20"""
            ).fetchall()
        for row in ready:
            pair, direction, qualified, entry, expiry, entry_price, exit_price, forced, qualified_result, candle = row
            message = (
                "PHOENIX 3 • 15-MINUTE OUTCOME\n"
                f"Pair: {pair}\nDirection: {direction}\n"
                f"Forecast candle: {candle[11:16]} UTC\n"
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
                    "UPDATE phoenix3_forecast_results_v2 SET notified_at=? WHERE signal_candle=? AND pair=?",
                    (datetime.now(timezone.utc).isoformat(), candle, pair),
                )


    def condition_diagnostics_text(self):
        """Show verified win/loss patterns by regime, side and confidence band."""
        predictions = self.predictions()
        if not predictions:
            return ("PHOENIX 3 • CONDITION DIAGNOSTICS\\n"
                    "No current model context is available. No condition-level claims made.")
        lines = ["PHOENIX 3 • VERIFIED CONDITION DIAGNOSTICS"]
        any_rows = False
        for prediction in predictions:
            pair = prediction["pair"]
            report = self.learning.condition_performance(
                pair, prediction["model_version"], min_decisive=30
            )
            lines.append(f"{pair} — {report['verified_forecasts']} verified outcomes")
            if not report["conditions"]:
                lines.append("No condition-level outcomes recorded yet.")
                continue
            any_rows = True
            for row in report["conditions"][:6]:
                rate = row["win_rate_pct_excluding_ties"]
                rate_text = f"{rate:.1f}%" if rate is not None else "n/a"
                interval = row["wilson_95_pct_excluding_ties"]
                ci_text = (f"95% Wilson {interval[0]:.1f}–{interval[1]:.1f}%"
                           if interval else "95% Wilson n/a")
                lines.append(
                    f"{row['regime']} / {row['side']} / {row['confidence_band']}: "
                    f"{row['wins']}W-{row['losses']}L-{row['ties']}T; "
                    f"{rate_text}; n={row['decisive_signals']} decisive; "
                    f"{row['evidence']} ({ci_text})"
                )
        if not any_rows:
            lines.append("No verified condition samples yet. Continue paper observation.")
        lines.append("Only verified outcomes are counted; small samples are labelled insufficient.")
        return "\\n".join(lines)

    def availability_status_text(self):
        """Explain why no forecast is visible yet; never disguise missing inputs."""
        details = []
        for pair in PAIRS:
            report = Path("/data/phoenix3_itick_models") / f"{pair}_report.json"
            if not report.exists():
                details.append(f"{pair}: model report not found — model validation/training is still pending")
                continue
            try:
                m15 = self.collector.load_m15(pair)
                m1 = self.collector.load_m1(pair)
            except Exception as exc:
                details.append(f"{pair}: market-data check failed ({type(exc).__name__}); retrying")
                continue
            if m15.empty or m1.empty:
                missing = []
                if m15.empty:
                    missing.append("M15")
                if m1.empty:
                    missing.append("M1")
                details.append(f"{pair}: market data not found yet ({'/'.join(missing)}); waiting for feed")
            else:
                details.append(
                    f"{pair}: data found (M15={len(m15):,}, M1={len(m1):,}); "
                    "prediction analysis is processing"
                )
        return (
            "PHOENIX 3 • PREDICTION STATUS\\n"
            + "\\n".join(details)
            + "\\nThe bot is still checking automatically. I will send a BUY/SELL forecast "
              "when a valid completed candle and model output are available."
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
        with self.learning.connect() as db:
            ledger_forecasts = db.execute("SELECT COUNT(*) FROM forecasts").fetchone()[0]
            ledger_outcomes = db.execute("SELECT COUNT(*) FROM forecast_events WHERE event_type='OUTCOME_VERIFIED'").fetchone()[0]
            ledger_pending = db.execute("SELECT COUNT(*) FROM forecasts f WHERE NOT EXISTS (SELECT 1 FROM forecast_events e WHERE e.forecast_id=f.id AND e.event_type IN ('OUTCOME_VERIFIED','SIGNAL_CANCELLED'))").fetchone()[0]
        return (
            "PHOENIX 3 status\n"
            + "\n".join(details)
            + f"\nModels: {'both validated reports present' if all_ready else 'validation/training pending'}"
            + f"\nLearning ledger: {ledger_forecasts} forecasts; {ledger_outcomes} verified outcomes; {ledger_pending} awaiting verification"
            + "\nResearch candidates: every 6 hours, isolated; never auto-promoted"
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
                    self.settle_learning_forecasts()
                    if owner:
                        await self.settle_due_forecasts(client, owner)
                    results = self.predictions()
                    if results:
                        last_status_notice = None
                        self.record_learning_forecasts(results)
                        if owner:
                            best = self.best_prediction(results)
                            latest = best["close_time"]
                            candle_key = latest.isoformat()
                            if candle_key != last_sent:
                                message = self.format_signal(results, scheduled=True)
                                if message:
                                    await self.send(client, owner, message)
                                    self.record_forecast(best, delivered_at=datetime.now(timezone.utc))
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

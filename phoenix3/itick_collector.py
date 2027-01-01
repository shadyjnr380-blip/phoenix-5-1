from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from contextlib import contextmanager

import httpx
import numpy as np
import pandas as pd

from .biquote_collector import SCHEMA

log = logging.getLogger("phoenix3.itick_collector")
PAIRS = ("EURUSD", "GBPUSD")


def _metric_snapshot(metrics):
    """Keep deployment logs concise while exposing distinct validation tracks."""
    keys = (
        "rows", "signals", "coverage_pct", "wins", "losses", "ties",
        "accuracy_pct_excluding_ties", "accuracy_wilson_95_pct_excluding_ties",
        "expectancy_per_stake", "break_even_win_rate_pct", "brier_score",
        "log_loss", "expected_calibration_error_10bin",
    )
    return {key: metrics.get(key) for key in keys if key in metrics}
FEED_ID = "ITICK_FOREX_KLINE_V1"
MODEL_FEED_TYPE = "ITICK_FOREX_KLINE — iTick OHLC; execution-price equivalence to Pocket Option is unverified"
BASE_URL = os.environ.get("ITICK_API_BASE_URL", "https://api-free.itick.org").rstrip("/")
RATE_INTERVAL = 13.5  # Free plan: no more than five REST calls per minute.


class ItickCollector:
    """iTick-only M1 archive, locally aggregated M15 features and paper research."""

    def __init__(self, db_path=None, days=None):
        self.db_path = Path(db_path or os.environ.get("PHOENIX_DB_PATH", "/data/phoenix_biquote.sqlite3"))
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.days = int(days or os.environ.get("ITICK_HISTORY_DAYS", "45"))
        if not 30 <= self.days <= 180:
            raise ValueError("ITICK_HISTORY_DAYS must be between 30 and 180")
        self.token = os.environ.get("ITICK_API_TOKEN", "").strip()
        if not self.token:
            raise RuntimeError("ITICK_API_TOKEN is not configured")
        self._last_request = 0.0
        with self.connect() as db:
            db.executescript(SCHEMA)
            db.execute("""CREATE TABLE IF NOT EXISTS itick_history_state (
                pair TEXT PRIMARY KEY, oldest_timestamp TEXT, target_start TEXT,
                completed INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL
            )""")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db_path, timeout=30)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    async def _throttle(self):
        loop = asyncio.get_running_loop()
        now = loop.time()
        wait = RATE_INTERVAL - (now - self._last_request)
        if self._last_request and wait > 0:
            await asyncio.sleep(wait)
        self._last_request = loop.time()

    async def _request(self, client, et_ms=None, limit=500):
        """Fetch each pair separately; retry free-tier rate limits without losing progress."""
        data = {}
        for pair in PAIRS:
            params = {"region": "GB", "code": pair, "kType": "1", "limit": str(limit)}
            if et_ms is not None:
                params["et"] = str(int(et_ms))
            for attempt in range(6):
                await self._throttle()
                response = await client.get(
                    f"{BASE_URL}/forex/kline", params=params,
                    headers={"accept": "application/json", "token": self.token},
                )
                if response.status_code == 429:
                    retry_header = response.headers.get("Retry-After", "")
                    try:
                        retry_seconds = max(65.0, float(retry_header))
                    except (TypeError, ValueError):
                        retry_seconds = 65.0
                    log.warning(
                        "iTick free-tier rate limit pair=%s; waiting %.0f seconds before retry %d/5",
                        pair, retry_seconds, attempt + 1
                    )
                    await asyncio.sleep(retry_seconds)
                    continue
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict) or payload.get("code") != 0:
                    raise RuntimeError(
                        f"iTick K-line API rejected {pair}: code={payload.get('code') if isinstance(payload, dict) else 'invalid'} "
                        f"message={payload.get('msg') if isinstance(payload, dict) else 'invalid response'}"
                    )
                rows = payload.get("data")
                if not isinstance(rows, list):
                    raise RuntimeError(f"iTick {pair} K-line response has an unexpected data shape")
                data[pair] = rows
                break
            else:
                raise RuntimeError(f"iTick rate limit persisted after retries for {pair}")
        return data

    @staticmethod
    def _bars_frame(rows, now):
        if not isinstance(rows, list):
            raise ValueError("iTick pair K-line payload must be a list")
        parsed = []
        for bar in rows:
            try:
                ts = pd.to_datetime(int(bar["t"]), unit="ms", utc=True)
                vals = {k: float(bar[field]) for k, field in
                        (("open", "o"), ("high", "h"), ("low", "l"), ("close", "c"))}
                vol = float(bar["v"]) if bar.get("v") is not None else np.nan
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if ts.second or ts.microsecond or ts + pd.Timedelta(minutes=1) > pd.Timestamp(now):
                continue  # Exclude the current, incomplete minute.
            if not np.isfinite(list(vals.values())).all() or min(vals.values()) <= 0:
                continue
            if vals["high"] < max(vals["open"], vals["low"], vals["close"]):
                continue
            if vals["low"] > min(vals["open"], vals["high"], vals["close"]):
                continue
            parsed.append({"timestamp": ts, **vals, "volume": vol})
        if not parsed:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"],
                                index=pd.DatetimeIndex([], tz="UTC", name="timestamp"))
        frame = pd.DataFrame(parsed).set_index("timestamp").sort_index()
        return frame[~frame.index.duplicated(keep="last")]

    def store_m1(self, pair, frame):
        inserted = 0
        with self.connect() as db:
            for ts, row in frame.iterrows():
                cur = db.execute(
                    """INSERT OR IGNORE INTO execution_m1
                    (feed_id,pair,open_time,open,high,low,close,tick_volume)
                    VALUES(?,?,?,?,?,?,?,?)""",
                    (FEED_ID, pair, ts.isoformat(), float(row.open), float(row.high),
                     float(row.low), float(row.close),
                     None if pd.isna(row.volume) else float(row.volume)))
                inserted += cur.rowcount
        return inserted

    def load_m1(self, pair):
        with self.connect() as db:
            rows = db.execute(
                """SELECT open_time,open,high,low,close,tick_volume FROM execution_m1
                WHERE feed_id=? AND pair=? ORDER BY open_time""", (FEED_ID, pair)).fetchall()
        if not rows:
            return pd.DataFrame(columns=["open","high","low","close","volume"],
                                index=pd.DatetimeIndex([], tz="UTC", name="timestamp"))
        frame = pd.DataFrame(rows, columns=["timestamp","open","high","low","close","volume"])
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
        return frame.set_index("timestamp").sort_index()

    def load_m15(self, pair):
        with self.connect() as db:
            rows = db.execute(
                """SELECT close_time,open,high,low,close,tick_volume FROM candles_m15
                WHERE feed_id=? AND pair=? ORDER BY close_time""", (FEED_ID, pair)
            ).fetchall()
        if not rows:
            return pd.DataFrame(columns=["open","high","low","close","volume"],
                                index=pd.DatetimeIndex([], tz="UTC", name="timestamp"))
        frame = pd.DataFrame(rows, columns=["timestamp","open","high","low","close","volume"])
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
        return frame.set_index("timestamp").sort_index()

    def build_m15(self, pair):
        m1 = self.load_m1(pair)
        if m1.empty:
            return 0
        # iTick M1 timestamps are bar starts. Build only complete UTC M15 bars.
        grouped = m1.resample("15min", label="right", closed="left")
        m15 = grouped.agg({
            "open": "first", "high": "max", "low": "min", "close": "last",
            "volume": lambda x: x.sum(min_count=1)
        })
        counts = grouped["close"].count()
        m15 = m15.loc[counts == 15].dropna(subset=["open","high","low","close"])
        inserted = 0
        with self.connect() as db:
            for close_time, row in m15.iterrows():
                open_time = close_time - pd.Timedelta(minutes=15)
                cur = db.execute(
                    """INSERT OR IGNORE INTO candles_m15
                    (feed_id,pair,open_time,close_time,open,high,low,close,tick_volume)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
                    (FEED_ID,pair,open_time.isoformat(),close_time.isoformat(),
                     float(row.open),float(row.high),float(row.low),float(row.close),
                     None if pd.isna(row.volume) else float(row.volume)))
                inserted += cur.rowcount
        return inserted

    def record_history(self, pair, oldest, target, completed):
        with self.connect() as db:
            db.execute(
                """INSERT INTO itick_history_state(pair,oldest_timestamp,target_start,completed,updated_at)
                VALUES(?,?,?,?,?) ON CONFLICT(pair) DO UPDATE SET
                oldest_timestamp=excluded.oldest_timestamp,target_start=excluded.target_start,
                completed=excluded.completed,updated_at=excluded.updated_at""",
                (pair, oldest.isoformat() if oldest is not None else None,
                 target.isoformat(), int(completed), datetime.now(timezone.utc).isoformat()))

    async def backfill(self, client=None):
        """Resume-safe backward M1 pagination; batch endpoint covers both pairs per call."""
        owns_client = client is None
        if owns_client:
            client = httpx.AsyncClient(timeout=30.0)
        try:
            now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
            target = now - timedelta(days=self.days)
            # Resume from the oldest already archived iTick M1 bar instead of
            # downloading the latest pages again after a deploy/restart.
            with self.connect() as db:
                existing_oldest = db.execute(
                    "SELECT MIN(open_time) FROM execution_m1 WHERE feed_id=?",
                    (FEED_ID,)
                ).fetchone()[0]
            if existing_oldest:
                oldest_dt = pd.to_datetime(existing_oldest, utc=True).to_pydatetime()
                if oldest_dt <= target:
                    log.info("iTick archive already reaches requested start %s; skipping historical download", target.isoformat())
                    return {
                        pair: {"m1_rows": len(self.load_m1(pair)), "oldest_m1": self.load_m1(pair).index[0].isoformat()}
                        for pair in PAIRS
                    }
                cursor = int(oldest_dt.timestamp() * 1000) - 60_000
            else:
                cursor = int(now.timestamp() * 1000)
            page_count = 0
            while True:
                data = await self._request(client, et_ms=cursor, limit=500)
                earliest = None
                inserted = 0
                for pair in PAIRS:
                    raw_rows = data.get(pair, [])
                    frame = self._bars_frame(raw_rows, now)
                    log.info("iTick parse pair=%s received=%d accepted=%d first_t=%s fields=%s",
                             pair, len(raw_rows), len(frame),
                             raw_rows[0].get("t") if raw_rows else None,
                             sorted(raw_rows[0].keys()) if raw_rows else [])
                    if not frame.empty:
                        inserted += self.store_m1(pair, frame)
                        first = int(frame.index[0].timestamp() * 1000)
                        earliest = first if earliest is None else min(earliest, first)
                page_count += 1
                received = sum(len(data.get(pair, [])) for pair in PAIRS)
                log.info("iTick historical page=%d received_m1=%d inserted_m1=%d cursor=%s",
                         page_count, received, inserted, cursor)
                if earliest is None:
                    log.warning("iTick historical pagination returned no bars; stopping safely")
                    break
                if earliest >= cursor:
                    raise RuntimeError(
                        "iTick ignored the historical end-time cursor; refusing to loop over duplicate latest bars"
                    )
                cursor = earliest - 60_000  # Move back one full minute; API rounds et to minute boundaries.
                if pd.to_datetime(earliest, unit="ms", utc=True).to_pydatetime() <= target:
                    break
                if page_count >= 2000:
                    raise RuntimeError("iTick backfill safety page limit reached")
            summary = {}
            for pair in PAIRS:
                m1 = self.load_m1(pair)
                self.build_m15(pair)
                with self.connect() as db:
                    n15 = db.execute(
                        "SELECT COUNT(*) FROM candles_m15 WHERE feed_id=? AND pair=?",
                        (FEED_ID,pair)).fetchone()[0]
                oldest = m1.index[0].to_pydatetime() if not m1.empty else None
                self.record_history(pair, oldest, target, oldest is not None and oldest <= target)
                summary[pair] = {"m1_rows": len(m1), "m15_rows": n15,
                                 "oldest_m1": m1.index[0].isoformat() if not m1.empty else None}
                if n15 < 1500:
                    raise RuntimeError(f"{pair} has only {n15} complete M15 bars; need at least 1500")
            log.info("iTick historical backfill complete summary=%s", summary)
            return summary
        finally:
            if owns_client:
                await client.aclose()

    async def collect_latest(self, client=None):
        owns_client = client is None
        if owns_client:
            client = httpx.AsyncClient(timeout=20.0)
        try:
            data = await self._request(client, limit=3)
            now = datetime.now(timezone.utc)
            result = {}
            for pair in PAIRS:
                frame = self._bars_frame(data.get(pair, []), now)
                inserted = self.store_m1(pair, frame)
                m15_inserted = self.build_m15(pair)
                m1 = self.load_m1(pair)
                latest = m1.index[-1] if not m1.empty else None
                age = (pd.Timestamp(now) - latest - pd.Timedelta(minutes=1)).total_seconds() if latest is not None else None
                status = "healthy" if age is not None and 0 <= age <= 180 else "stale"
                result[pair] = {"status": status, "m1_inserted": inserted,
                                "m15_inserted": m15_inserted, "latest_m1_open": latest.isoformat() if latest is not None else None,
                                "age_seconds": age}
                log.info("iTick live pair=%s status=%s m1_inserted=%d m15_inserted=%d age_seconds=%s",
                         pair, status, inserted, m15_inserted, round(age,1) if age is not None else None)
            return result
        finally:
            if owns_client:
                await client.aclose()

    async def run_forever(self):
        async with httpx.AsyncClient(timeout=30.0) as client:
            await self.backfill(client)
            # Bootstrap and scheduled retrains are ALWAYS isolated candidates.
            # Never write a newly trained model into the active inference directory.
            retrain_interval = max(3600, int(os.environ.get("PHOENIX_RETRAIN_INTERVAL_SECONDS", "21600")))

            async def train_candidate(reason):
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                candidate_dir = Path("/data/phoenix3_candidates") / stamp
                try:
                    reports = await asyncio.to_thread(self.train_and_validate, str(candidate_dir))
                    log.info(
                        "Research candidate completed reason=%s path=%s pairs=%s; "
                        "active champion unchanged and human approval required",
                        reason, candidate_dir, ",".join(sorted(reports))
                    )
                except Exception:
                    log.exception(
                        "Research candidate failed reason=%s; active champion unchanged",
                        reason
                    )

            await train_candidate("startup")
            next_research_at = asyncio.get_running_loop().time() + retrain_interval
            while True:
                try:
                    await self.collect_latest(client)
                except Exception:
                    log.exception("iTick live collection failed; will retry")
                if asyncio.get_running_loop().time() >= next_research_at:
                    await train_candidate("scheduled")
                    next_research_at = asyncio.get_running_loop().time() + retrain_interval
                await asyncio.sleep(RATE_INTERVAL)

    def train_and_validate(self, output_dir):
        from .engine import research
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        reports = {}
        for pair in PAIRS:
            m1 = self.load_m1(pair)
            with self.connect() as db:
                rows = db.execute(
                    """SELECT close_time,open,high,low,close,tick_volume FROM candles_m15
                    WHERE feed_id=? AND pair=? ORDER BY close_time""", (FEED_ID,pair)).fetchall()
            m15 = pd.DataFrame(rows, columns=["timestamp","open","high","low","close","volume"])
            m15["timestamp"] = pd.to_datetime(m15["timestamp"], utc=True)
            m15 = m15.set_index("timestamp").sort_index()
            if len(m15) < 1500 or len(m1) < 20000:
                raise RuntimeError(f"{pair} lacks sufficient iTick M15/M1 data for model validation")
            m1.to_csv(output / f"{pair}_source_m1.csv", index_label="timestamp")
            m15.to_csv(output / f"{pair}_source_m15.csv", index_label="timestamp")
            report = research(
                pair, m15, payout=0.50, expiry_bars=1, neutral_move=0.0,
                output_dir=output,
                feed_type=MODEL_FEED_TYPE,
                execution_m1=m1, entry_lead_seconds=60, expiry_minutes=15
            )
            reports[pair] = {
                "qualified_locked_test": report.get("test", {}),
                "forced_direction_locked_test": report.get("forced_direction_test", {}),
                "flex_locked_test": report.get("flex_test", {}),
            }
            log.info(
                "iTick model research completed pair=%s qualified=%s forced_direction=%s flex_experimental=%s thresholds=%s",
                pair,
                _metric_snapshot(reports[pair]["qualified_locked_test"]),
                _metric_snapshot(reports[pair]["forced_direction_locked_test"]),
                _metric_snapshot(reports[pair]["flex_locked_test"]),
                report.get("thresholds", {}),
            )
        return reports

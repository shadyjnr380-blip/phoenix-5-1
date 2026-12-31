from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

FEED_ID = "BIQUOTE_MID_V1"
PAIR = "EURUSD"
PAIRS = ("EURUSD", "GBPUSD")
M15_INTERVAL = "15m"
M1_INTERVAL = "1m"
API_URL = "https://biquote.io/api/{symbol}/ohlc"
log = logging.getLogger("phoenix3.biquote_collector")


def _parse_bars(payload: dict, interval: str, timestamp_shift_minutes: int, pair: str = PAIR) -> pd.DataFrame:
    if pair not in PAIRS or payload.get("symbol") != pair or payload.get("interval") != interval:
        raise ValueError(f"Biquote response must be {pair} / {interval}")
    bars = payload.get("bars")
    if not isinstance(bars, list):
        raise ValueError("Biquote response is missing its bars list")
    rows = []
    for bar in bars:
        if bar.get("isOpen", False) or bar.get("backfilled", False):
            continue
        opened = pd.to_datetime(bar.get("openTime"), utc=True, errors="coerce")
        if pd.isna(opened) or opened.second or opened.microsecond:
            continue
        if interval == "15m" and opened.minute % 15:
            continue
        values = {}
        for key in ("open", "high", "low", "close"):
            try:
                values[key] = float(bar[key])
            except (KeyError, TypeError, ValueError):
                values[key] = np.nan
        if not np.isfinite(list(values.values())).all() or min(values.values()) <= 0:
            continue
        if values["high"] < max(values["open"], values["low"], values["close"]):
            continue
        if values["low"] > min(values["open"], values["high"], values["close"]):
            continue
        tick_volume = bar.get("tickVolume")
        try:
            tick_volume = float(tick_volume) if tick_volume is not None else np.nan
        except (TypeError, ValueError):
            tick_volume = np.nan
        rows.append({"timestamp": opened + pd.Timedelta(minutes=timestamp_shift_minutes),
                     **values, "volume": tick_volume})
    if not rows:
        return pd.DataFrame(columns=["open","high","low","close","volume"],
                            index=pd.DatetimeIndex([], tz="UTC", name="timestamp"))
    frame = pd.DataFrame(rows).set_index("timestamp").sort_index()
    return frame[~frame.index.duplicated(keep="last")]


def parse_biquote_m15(payload: dict, pair: str = PAIR) -> pd.DataFrame:
    """Completed M15 bars indexed by UTC bar-close time."""
    return _parse_bars(payload, M15_INTERVAL, 15, pair)


def parse_biquote_m1(payload: dict, pair: str = PAIR) -> pd.DataFrame:
    """Completed M1 bars indexed by UTC bar-open time for execution labels."""
    return _parse_bars(payload, M1_INTERVAL, 0, pair)


SCHEMA = """
CREATE TABLE IF NOT EXISTS candles_m15 (
 feed_id TEXT NOT NULL, pair TEXT NOT NULL, open_time TEXT NOT NULL, close_time TEXT NOT NULL,
 open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL, tick_volume REAL,
 PRIMARY KEY(feed_id,pair,open_time)
);
CREATE INDEX IF NOT EXISTS idx_candles_m15_close ON candles_m15(feed_id,pair,close_time);
CREATE TABLE IF NOT EXISTS execution_m1 (
 feed_id TEXT NOT NULL, pair TEXT NOT NULL, open_time TEXT NOT NULL,
 open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL, tick_volume REAL,
 PRIMARY KEY(feed_id,pair,open_time)
);
CREATE INDEX IF NOT EXISTS idx_execution_m1_open ON execution_m1(feed_id,pair,open_time);
CREATE TABLE IF NOT EXISTS collection_health (
 id INTEGER PRIMARY KEY AUTOINCREMENT, checked_at TEXT NOT NULL, feed_id TEXT NOT NULL,
 status TEXT NOT NULL, bars_received INTEGER NOT NULL, bars_inserted INTEGER NOT NULL,
 latest_close_time TEXT, age_seconds REAL, details TEXT NOT NULL
);
"""


class BiquoteM15Collector:
    """Collect M15 features and M1 scheduled-entry/expiry prices."""

    def __init__(self, db_path="phoenix_biquote.sqlite3", timeout=20, pair=PAIR):
        if pair not in PAIRS:
            raise ValueError(f"Unsupported Biquote pair: {pair}")
        self.pair = pair
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        with self.connect() as db:
            db.executescript(SCHEMA)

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

    def store(self, frame: pd.DataFrame) -> int:
        inserted = 0
        with self.connect() as db:
            for close_time, row in frame.iterrows():
                open_time = close_time - pd.Timedelta(minutes=15)
                cur = db.execute(
                    """INSERT OR IGNORE INTO candles_m15
                    (feed_id,pair,open_time,close_time,open,high,low,close,tick_volume)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
                    (FEED_ID,self.pair,open_time.isoformat(),close_time.isoformat(),
                     float(row.open),float(row.high),float(row.low),float(row.close),
                     None if pd.isna(row.volume) else float(row.volume)))
                inserted += cur.rowcount
        return inserted

    def store_m1(self, frame: pd.DataFrame) -> int:
        inserted = 0
        with self.connect() as db:
            for open_time, row in frame.iterrows():
                cur = db.execute(
                    """INSERT OR IGNORE INTO execution_m1
                    (feed_id,pair,open_time,open,high,low,close,tick_volume)
                    VALUES(?,?,?,?,?,?,?,?)""",
                    (FEED_ID,self.pair,open_time.isoformat(),float(row.open),float(row.high),
                     float(row.low),float(row.close),None if pd.isna(row.volume) else float(row.volume)))
                inserted += cur.rowcount
        return inserted

    def load(self, limit=None) -> pd.DataFrame:
        if limit is not None and int(limit) < 1:
            raise ValueError("limit must be a positive integer")
        query = "SELECT close_time,open,high,low,close,tick_volume FROM candles_m15 WHERE feed_id=? AND pair=? ORDER BY close_time"
        params = [FEED_ID,self.pair]
        if limit is not None:
            query = "SELECT close_time,open,high,low,close,tick_volume FROM candles_m15 WHERE feed_id=? AND pair=? ORDER BY close_time DESC LIMIT ?"
            params.append(int(limit))
        with self.connect() as db:
            rows = db.execute(query,params).fetchall()
        rows.reverse()
        if not rows:
            return pd.DataFrame(columns=["open","high","low","close","volume"],
                                index=pd.DatetimeIndex([],tz="UTC",name="timestamp"))
        frame = pd.DataFrame(rows,columns=["timestamp","open","high","low","close","volume"])
        frame["timestamp"] = pd.to_datetime(frame["timestamp"],utc=True)
        return frame.set_index("timestamp").sort_index()

    def load_m1(self, limit=None) -> pd.DataFrame:
        if limit is not None and int(limit) < 1:
            raise ValueError("limit must be a positive integer")
        query = "SELECT open_time,open,high,low,close,tick_volume FROM execution_m1 WHERE feed_id=? AND pair=? ORDER BY open_time"
        params = [FEED_ID,self.pair]
        if limit is not None:
            query = "SELECT open_time,open,high,low,close,tick_volume FROM execution_m1 WHERE feed_id=? AND pair=? ORDER BY open_time DESC LIMIT ?"
            params.append(int(limit))
        with self.connect() as db:
            rows = db.execute(query,params).fetchall()
        rows.reverse()
        if not rows:
            return pd.DataFrame(columns=["open","high","low","close","volume"],
                                index=pd.DatetimeIndex([],tz="UTC",name="timestamp"))
        frame = pd.DataFrame(rows,columns=["timestamp","open","high","low","close","volume"])
        frame["timestamp"] = pd.to_datetime(frame["timestamp"],utc=True)
        return frame.set_index("timestamp").sort_index()

    def record_health(self, status, received, inserted, latest_close, age, details):
        with self.connect() as db:
            db.execute(
                """INSERT INTO collection_health
                (checked_at,feed_id,status,bars_received,bars_inserted,latest_close_time,age_seconds,details)
                VALUES(?,?,?,?,?,?,?,?)""",
                (datetime.now(timezone.utc).isoformat(),FEED_ID,status,int(received),int(inserted),
                 latest_close.isoformat() if latest_close is not None else None,
                 float(age) if age is not None else None,json.dumps(details,allow_nan=False)))

    async def backfill_history(self, days=30, client=None, now=None):
        """Fetch same-feed historical candles in bounded windows before live collection.

        Biquote documents date-range OHLC queries and up to 1,000 bars per request.
        Windows are capped at 900 bars to avoid truncation at the provider limit.
        """
        if not isinstance(days, (int, float)) or days <= 0 or days > 365:
            raise ValueError("Backfill days must be greater than zero and at most 365")
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            raise ValueError("Backfill reference time must be timezone-aware")
        owns_client = client is None
        if owns_client:
            client = httpx.AsyncClient(timeout=self.timeout)
        totals = {"m15_received": 0, "m15_inserted": 0, "m1_received": 0, "m1_inserted": 0}
        start = now - timedelta(days=float(days))
        try:
            for interval, minutes_per_bar in ((M15_INTERVAL, 15), (M1_INTERVAL, 1)):
                cursor = start
                while cursor < now:
                    window_end = min(now, cursor + timedelta(minutes=900 * minutes_per_bar))
                    params = {
                        "interval": interval,
                        "limit": 1000,
                        "from": cursor.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                        "to": window_end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                    }
                    response = await client.get(API_URL.format(symbol=self.pair), params=params)
                    response.raise_for_status()
                    frame = (_parse_bars(response.json(), interval, 15, self.pair)
                             if interval == M15_INTERVAL
                             else _parse_bars(response.json(), interval, 0, self.pair))
                    # M15 parser indexes by close time; the provider's range is by bar-open time.
                    range_index = frame.index - pd.Timedelta(minutes=15) if interval == M15_INTERVAL else frame.index
                    frame = frame.loc[(range_index >= cursor) & (range_index < window_end)]
                    inserted = self.store(frame) if interval == M15_INTERVAL else self.store_m1(frame)
                    key = "m15" if interval == M15_INTERVAL else "m1"
                    totals[key + "_received"] += len(frame)
                    totals[key + "_inserted"] += inserted
                    cursor = window_end
            log.info(
                "Biquote historical backfill pair=%s days=%s m15_received=%d m15_inserted=%d "
                "m1_received=%d m1_inserted=%d",
                self.pair, days, totals["m15_received"], totals["m15_inserted"],
                totals["m1_received"], totals["m1_inserted"],
            )
            return totals
        finally:
            if owns_client:
                await client.aclose()

    async def collect_once(self, client=None, now=None):
        now = now or datetime.now(timezone.utc)
        owns_client = client is None
        if owns_client:
            client = httpx.AsyncClient(timeout=self.timeout)
        try:
            r15 = await client.get(API_URL.format(symbol=self.pair),params={"interval":M15_INTERVAL,"limit":192})
            r15.raise_for_status()
            r1 = await client.get(API_URL.format(symbol=self.pair),params={"interval":M1_INTERVAL,"limit":300})
            r1.raise_for_status()
            m15 = parse_biquote_m15(r15.json(), self.pair)
            m1 = parse_biquote_m1(r1.json(), self.pair)
            inserted15, inserted1 = self.store(m15), self.store_m1(m1)
            latest15 = m15.index[-1] if not m15.empty else None
            latest1_close = m1.index[-1] + pd.Timedelta(minutes=1) if not m1.empty else None
            age15 = (now-latest15.to_pydatetime()).total_seconds() if latest15 is not None else None
            age1 = (now-latest1_close.to_pydatetime()).total_seconds() if latest1_close is not None else None
            healthy = (age15 is not None and 0 <= age15 <= 1200 and
                       age1 is not None and 0 <= age1 <= 180)
            status = "healthy" if healthy else "stale"
            details = {"pair":self.pair,"feed_id":FEED_ID,"price_basis":"mid",
                       "m15_received":len(m15),"m15_inserted":inserted15,
                       "m1_received":len(m1),"m1_inserted":inserted1,
                       "m1_latest_close_age_seconds":age1,"backfilled_excluded":True}
            self.record_health(status,len(m15)+len(m1),inserted15+inserted1,latest15,age15,details)
            log.info(
                "Biquote cycle pair=%s status=%s m15_received=%d m15_inserted=%d "
                "m1_received=%d m1_inserted=%d m15_age_seconds=%s m1_age_seconds=%s",
                self.pair, status, len(m15), inserted15, len(m1), inserted1,
                round(age15, 1) if age15 is not None else None,
                round(age1, 1) if age1 is not None else None,
            )
            return {"status":status,"feed_id":FEED_ID,
                    "m15_received":len(m15),"m15_inserted":inserted15,
                    "m1_received":len(m1),"m1_inserted":inserted1,
                    "latest_m15_close_time":latest15.isoformat() if latest15 is not None else None,
                    "latest_m1_close_time":latest1_close.isoformat() if latest1_close is not None else None,
                    "m15_age_seconds":age15,"m1_age_seconds":age1}
        except Exception as exc:
            self.record_health("error",0,0,None,None,
                               {"error_type":type(exc).__name__,"error":str(exc)})
            raise
        finally:
            if owns_client:
                await client.aclose()

    async def run_forever(self, interval_seconds=60, stop_event=None):
        if interval_seconds < 15:
            raise ValueError("Collector interval must be at least 15 seconds")
        while stop_event is None or not stop_event.is_set():
            try:
                await self.collect_once()
            except Exception:
                log.exception("Biquote collection cycle failed; will retry")
            if stop_event is not None and stop_event.is_set():
                break
            if stop_event is None:
                await asyncio.sleep(interval_seconds)
            else:
                try:
                    await asyncio.wait_for(stop_event.wait(),timeout=interval_seconds)
                except asyncio.TimeoutError:
                    pass

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

FEED_ID = "BIQUOTE_MID_V1"
PAIR = "EURUSD"
INTERVAL = "15m"
API_URL = "https://biquote.io/api/EURUSD/ohlc"


def parse_biquote_m15(payload: dict) -> pd.DataFrame:
    """Parse closed, non-backfilled EURUSD M15 mid-price bars."""
    if payload.get("symbol") != PAIR or payload.get("interval") != INTERVAL:
        raise ValueError("Biquote response must be EURUSD / 15m")
    bars = payload.get("bars")
    if not isinstance(bars, list):
        raise ValueError("Biquote response is missing its bars list")
    rows = []
    for bar in bars:
        if bar.get("isOpen", False) or bar.get("backfilled", False):
            continue
        opened = pd.to_datetime(bar.get("openTime"), utc=True, errors="coerce")
        if pd.isna(opened) or opened.minute % 15 or opened.second or opened.microsecond:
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
        rows.append({
            "timestamp": opened + pd.Timedelta(minutes=15),
            **values,
            "volume": tick_volume,
        })
    if not rows:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"],
                            index=pd.DatetimeIndex([], tz="UTC", name="timestamp"))
    frame = pd.DataFrame(rows).set_index("timestamp").sort_index()
    return frame[~frame.index.duplicated(keep="last")]


SCHEMA = """
CREATE TABLE IF NOT EXISTS candles (
    feed_id TEXT NOT NULL,
    pair TEXT NOT NULL,
    open_time TEXT NOT NULL,
    close_time TEXT NOT NULL,
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    close REAL NOT NULL,
    tick_volume REAL,
    PRIMARY KEY(feed_id, pair, open_time)
);
CREATE INDEX IF NOT EXISTS idx_candles_close ON candles(feed_id, pair, close_time);
CREATE TABLE IF NOT EXISTS collection_health (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    checked_at TEXT NOT NULL,
    feed_id TEXT NOT NULL,
    status TEXT NOT NULL,
    bars_received INTEGER NOT NULL,
    bars_inserted INTEGER NOT NULL,
    latest_close_time TEXT,
    age_seconds REAL,
    details TEXT NOT NULL
);
"""


class BiquoteM15Collector:
    """Idempotent collector. The database path must be on persistent storage."""

    def __init__(self, db_path="phoenix_biquote.sqlite3", timeout=20):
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
                    """INSERT OR IGNORE INTO candles
                    (feed_id,pair,open_time,close_time,open,high,low,close,tick_volume)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
                    (FEED_ID, PAIR, open_time.isoformat(), close_time.isoformat(),
                     float(row.open), float(row.high), float(row.low), float(row.close),
                     None if pd.isna(row.volume) else float(row.volume))
                )
                inserted += cur.rowcount
        return inserted

    def load(self, limit=None) -> pd.DataFrame:
        if limit is not None and int(limit) < 1:
            raise ValueError("limit must be a positive integer")
        query = """SELECT close_time,open,high,low,close,tick_volume
                   FROM candles WHERE feed_id=? AND pair=? ORDER BY close_time"""
        params = [FEED_ID, PAIR]
        if limit is not None:
            query = """SELECT close_time,open,high,low,close,tick_volume
                       FROM candles WHERE feed_id=? AND pair=?
                       ORDER BY close_time DESC LIMIT ?"""
            params.append(int(limit))
        with self.connect() as db:
            rows = db.execute(query, params).fetchall()
        rows.reverse()
        if not rows:
            return pd.DataFrame(columns=["open","high","low","close","volume"],
                                index=pd.DatetimeIndex([], tz="UTC", name="timestamp"))
        frame = pd.DataFrame(rows, columns=["timestamp","open","high","low","close","volume"])
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
        return frame.set_index("timestamp").sort_index()

    def record_health(self, status, received, inserted, latest_close, age, details):
        with self.connect() as db:
            db.execute(
                """INSERT INTO collection_health
                (checked_at,feed_id,status,bars_received,bars_inserted,latest_close_time,age_seconds,details)
                VALUES(?,?,?,?,?,?,?,?)""",
                (datetime.now(timezone.utc).isoformat(), FEED_ID, status, int(received),
                 int(inserted), latest_close.isoformat() if latest_close is not None else None,
                 float(age) if age is not None else None, json.dumps(details, allow_nan=False))
            )

    async def collect_once(self, client=None, now=None):
        now = now or datetime.now(timezone.utc)
        owns_client = client is None
        if owns_client:
            client = httpx.AsyncClient(timeout=self.timeout)
        try:
            response = await client.get(API_URL, params={"interval": INTERVAL, "limit": 192})
            response.raise_for_status()
            frame = parse_biquote_m15(response.json())
            inserted = self.store(frame)
            latest = frame.index[-1] if not frame.empty else None
            age = (now - latest.to_pydatetime()).total_seconds() if latest is not None else None
            status = "healthy" if age is not None and 0 <= age <= 1200 else "stale"
            details = {"pair": PAIR, "interval": INTERVAL, "price_basis": "mid",
                       "backfilled_excluded": True, "feed_id": FEED_ID}
            self.record_health(status, len(frame), inserted, latest, age, details)
            return {"status": status, "received": len(frame), "inserted": inserted,
                    "latest_close_time": latest.isoformat() if latest is not None else None,
                    "age_seconds": age, "feed_id": FEED_ID}
        except Exception as exc:
            self.record_health("error", 0, 0, None, None,
                               {"error_type": type(exc).__name__, "error": str(exc)})
            raise
        finally:
            if owns_client:
                await client.aclose()

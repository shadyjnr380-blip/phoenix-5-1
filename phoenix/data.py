from __future__ import annotations

import importlib
import logging
import time
from datetime import datetime, timedelta, timezone

import pandas as pd

from .common import ROOT, clean_ohlc

INSTRUMENT_NAMES = {
    "EURUSD": "INSTRUMENT_FX_MAJORS_EUR_USD",
    "GBPUSD": "INSTRUMENT_FX_MAJORS_GBP_USD",
    "USDJPY": "INSTRUMENT_FX_MAJORS_USD_JPY",
    "USDCHF": "INSTRUMENT_FX_MAJORS_USD_CHF",
    "AUDUSD": "INSTRUMENT_FX_MAJORS_AUD_USD",
    "USDCAD": "INSTRUMENT_FX_MAJORS_USD_CAD",
    "NZDUSD": "INSTRUMENT_FX_MAJORS_NZD_USD",
}


def _empty_ohlc():
    return pd.DataFrame(columns=["open", "high", "low", "close"])


def _normalise_m1(df):
    """Clean candles and require UTC minute-open timestamps."""
    if df is None or df.empty:
        return _empty_ohlc()

    x = clean_ohlc(df)
    if x.empty:
        return _empty_ohlc()

    aligned = (x.index.second == 0) & (x.index.microsecond == 0)
    return x.loc[aligned].sort_index()


def merge_history(existing, incoming):
    """Merge downloads without discarding older cached candles."""
    old = _normalise_m1(existing)
    new = _normalise_m1(incoming)

    if old.empty:
        return new
    if new.empty:
        return old

    merged = pd.concat([old, new]).sort_index()
    merged = merged[~merged.index.duplicated(keep="last")]
    return _normalise_m1(merged)


def _atomic_save(df, path):
    """Write to a temporary file, then atomically replace the cache."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")

    try:
        df.to_csv(temp, index_label="timestamp")
        temp.replace(path)
    finally:
        if temp.exists():
            temp.unlink()


def _duka_api():
    import dukascopy_python.compat as duka
    instruments = importlib.import_module(
        "dukascopy_python.compat.instruments"
    )
    return duka, instruments


def fetch_dukas(pair, start, end):
    duka, instruments = _duka_api()
    instrument = getattr(instruments, INSTRUMENT_NAMES[pair])

    result = duka.fetch(
        instrument,
        duka.INTERVAL_MIN_1,
        duka.OFFER_SIDE_BID,
        start,
        end,
    )

    if result is None or len(result) == 0:
        return _empty_ohlc()

    return _normalise_m1(result)


def download_pair(pair, days, batch_days=5):
    """Download bounded M1 batches and merge them with saved history."""
    if pair not in INSTRUMENT_NAMES:
        raise ValueError(f"Unsupported pair: {pair}")
    if days <= 0 or batch_days <= 0:
        raise ValueError("days and batch_days must be positive")

    end = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    start = end - timedelta(days=int(days))

    chunks = []
    failed_batches = []
    cursor = start

    while cursor < end:
        chunk_end = min(cursor + timedelta(days=batch_days), end)
        last_error = None

        for attempt in range(3):
            try:
                part = fetch_dukas(pair, cursor, chunk_end)
                if not part.empty:
                    chunks.append(part)
                last_error = None
                break
            except Exception as exc:
                last_error = exc
                logging.warning(
                    "%s batch failed (%s/3): %s",
                    pair, attempt + 1, exc,
                )
                if attempt < 2:
                    time.sleep(2 * (attempt + 1))

        if last_error is not None:
            failed_batches.append((cursor, chunk_end, str(last_error)))

        cursor = chunk_end

    # Never overwrite the cache after a partial download.
    if failed_batches:
        raise RuntimeError(
            f"{pair}: refusing incomplete download; "
            f"{len(failed_batches)} batch(es) failed"
        )

    if not chunks:
        raise RuntimeError(
            f"{pair}: no new Dukascopy data returned; existing cache preserved"
        )

    incoming = _normalise_m1(pd.concat(chunks).sort_index())

    if incoming.empty:
        raise RuntimeError(
            f"{pair}: downloaded data contained no valid candles"
        )

    path = ROOT / "data" / f"{pair}_M1.csv"
    existing = _empty_ohlc()

    if path.exists():
        cached = pd.read_csv(
            path,
            parse_dates=["timestamp"],
            index_col="timestamp",
        )
        existing = _normalise_m1(cached)

    data = merge_history(existing, incoming)

    if data.empty:
        raise RuntimeError(f"{pair}: merged history is empty")

    _atomic_save(data, path)

    logging.info(
        "%s: saved %d M1 candles from %s to %s",
        pair, len(data), data.index.min(), data.index.max(),
    )
    return data


def load_pair(pair, days, batch_days=5, refresh=True):
    path = ROOT / "data" / f"{pair}_M1.csv"

    if not refresh and path.exists():
        df = pd.read_csv(
            path,
            parse_dates=["timestamp"],
            index_col="timestamp",
        )
        return _normalise_m1(df)

    return download_pair(pair, days, batch_days)


def to_timeframe(m1, minutes):
    """
    M1 timestamps represent candle-open times.
    Output timestamps represent candle-close times.
    Only complete, aligned groups are returned.
    """
    if not isinstance(minutes, int) or minutes <= 0:
        raise ValueError("minutes must be a positive integer")

    x = _normalise_m1(m1)
    if x.empty:
        return _empty_ohlc()

    # Convert candle-open timestamps to candle-close timestamps.
    x.index = x.index + pd.Timedelta(minutes=1)

    rule = f"{minutes}min"
    grouped = x.resample(rule, label="right", closed="right")

    out = grouped.agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
    })

    counts = grouped["close"].count()

    # A group with missing M1 candles must never become a signal candle.
    complete = counts[counts == minutes].index
    out = out.loc[out.index.isin(complete)].dropna()

    return out[["open", "high", "low", "close"]]


def build_timeframes(m1):
    return {
        "M5": to_timeframe(m1, 5),
        "M15": to_timeframe(m1, 15),
        "H1": to_timeframe(m1, 60),
        "H4": to_timeframe(m1, 240),
    }

from __future__ import annotations
import importlib
import logging
import time
from datetime import datetime, timedelta, timezone
import pandas as pd
from .common import ROOT, clean_ohlc

# Dukascopy's compat instrument constants. The package exposes these names.
INSTRUMENT_NAMES = {
    "EURUSD": "INSTRUMENT_FX_MAJORS_EUR_USD",
    "GBPUSD": "INSTRUMENT_FX_MAJORS_GBP_USD",
    "USDJPY": "INSTRUMENT_FX_MAJORS_USD_JPY",
    "USDCHF": "INSTRUMENT_FX_MAJORS_USD_CHF",
    "AUDUSD": "INSTRUMENT_FX_MAJORS_AUD_USD",
    "USDCAD": "INSTRUMENT_FX_MAJORS_USD_CAD",
    "NZDUSD": "INSTRUMENT_FX_MAJORS_NZD_USD",
}

def _duka_api():
    import dukascopy_python.compat as duka
    instruments = importlib.import_module("dukascopy_python.compat.instruments")
    return duka, instruments

def fetch_dukas(pair, start, end):
    duka, instruments = _duka_api()
    const_name = INSTRUMENT_NAMES[pair]
    instrument = getattr(instruments, const_name)
    result = duka.fetch(
        instrument,
        duka.INTERVAL_MIN_1,
        duka.OFFER_SIDE_BID,
        start,
        end
    )
    if result is None or len(result) == 0:
        return pd.DataFrame()
    # Dukascopy returns a UTC timestamp index with OHLC columns.
    return clean_ohlc(result)

def download_pair(pair, days, batch_days=5):
    """Download M1 candles in bounded batches; cache raw candles locally."""
    import logging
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
                logging.warning("%s download batch failed (%s/3): %s", pair, attempt+1, exc)
                time.sleep(2 * (attempt + 1))
        if last_error is not None:
            failed_batches.append((cursor, chunk_end, str(last_error)))
        cursor = chunk_end

    if failed_batches:
        raise RuntimeError(
            f"{pair}: refusing to save incomplete history; "
            f"{len(failed_batches)} batch(es) failed"
        )

    if not chunks:
        raise RuntimeError(f"No Dukascopy data returned for {pair}. Check network/package/instrument.")

    data = pd.concat(chunks).sort_index()
    data = data[~data.index.duplicated(keep="last")]
    data = clean_ohlc(data)
    out = ROOT / "data"
    out.mkdir(exist_ok=True)
    data.to_csv(out / f"{pair}_M1.csv", index_label="timestamp")
    logging.info("%s: saved %d M1 candles from %s to %s", pair, len(data), data.index.min(), data.index.max())
    return data

def load_pair(pair, days, batch_days=5, refresh=True):
    path = ROOT / "data" / f"{pair}_M1.csv"
    if not refresh and path.exists():
        df = pd.read_csv(path, parse_dates=["timestamp"], index_col="timestamp")
        return clean_ohlc(df)
    return download_pair(pair, days, batch_days)

def to_timeframe(m1, minutes):
    """M1 input timestamps are candle-open times; output index marks candle close."""
    if not isinstance(minutes, int) or minutes <= 0:
        raise ValueError("minutes must be a positive integer")
    if m1 is None or m1.empty:
        return pd.DataFrame(columns=["open","high","low","close"])
    x = clean_ohlc(m1).sort_index()
    x.index = x.index + pd.Timedelta(minutes=1)
    rule = f"{minutes}min"
    out = x.resample(rule, label="right", closed="right").agg({
        "open":"first", "high":"max", "low":"min", "close":"last"
    }).dropna()
    # Discard partial bars: require all expected one-minute observations.
    counts = x["close"].resample(rule, label="right", closed="right").count()
    out = out.loc[counts[counts == minutes].index]
    return out

def build_timeframes(m1):
    return {
        "M5": to_timeframe(m1, 5),
        "M15": to_timeframe(m1, 15),
        "H1": to_timeframe(m1, 60),
        "H4": to_timeframe(m1, 240),
    }

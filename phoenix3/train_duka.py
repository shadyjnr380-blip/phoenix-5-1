from __future__ import annotations
import argparse
import importlib
import time
import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
import numpy as np
import pandas as pd
from .engine import research

INSTRUMENTS = {
    "EURUSD": "INSTRUMENT_FX_MAJORS_EUR_USD",
    "GBPUSD": "INSTRUMENT_FX_MAJORS_GBP_USD",
}


def download_m1(pair, days):
    import dukascopy_python.compat as duka
    instruments = importlib.import_module("dukascopy_python.compat.instruments")
    try:
        instrument = getattr(instruments, INSTRUMENTS[pair])
    except AttributeError as exc:
        raise RuntimeError(f"Dukascopy instrument constant unavailable for {pair}: {INSTRUMENTS[pair]}") from exc
    end = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    start = end - timedelta(days=days)
    chunks = []
    cursor = start
    while cursor < end:
        stop = min(cursor + timedelta(days=5), end)
        error = None
        for attempt in range(3):
            try:
                part = duka.fetch(instrument, duka.INTERVAL_MIN_1, duka.OFFER_SIDE_BID, cursor, stop)
                if part is not None and len(part):
                    chunks.append(part.copy())
                error = None
                break
            except Exception as exc:
                error = exc
                time.sleep(2 * (attempt + 1))
        if error is not None:
            raise RuntimeError(f"{pair} download failed for {cursor}: {error}")
        cursor = stop
        time.sleep(.15)
    if not chunks:
        raise RuntimeError(f"{pair}: no market data returned")
    x = pd.concat(chunks).sort_index()
    x.index = pd.to_datetime(x.index, utc=True, errors="coerce")
    x = x.loc[~x.index.isna()]
    x = x[~x.index.duplicated(keep="last")]
    x.columns = [str(c).lower() for c in x.columns]
    for c in ("open", "high", "low", "close"):
        x[c] = pd.to_numeric(x[c], errors="coerce")
    if "volume" in x.columns:
        x["volume"] = pd.to_numeric(x["volume"], errors="coerce")
    elif "tick_volume" in x.columns:
        x["volume"] = pd.to_numeric(x["tick_volume"], errors="coerce")
    else:
        # Never invent volume. Feature code will mark volume as unavailable.
        x["volume"] = np.nan
    x = x.dropna(subset=["open", "high", "low", "close"])
    return x[["open", "high", "low", "close", "volume"]]


def to_m15(m1):
    if not isinstance(m1.index, pd.DatetimeIndex) or m1.index.tz is None:
        raise ValueError("M1 data must have a timezone-aware DatetimeIndex")
    if m1.index.has_duplicates or not m1.index.is_monotonic_increasing:
        raise ValueError("M1 timestamps must be unique and increasing")
    if ((m1.index.second != 0) | (m1.index.microsecond != 0)).any():
        raise ValueError("M1 timestamps must be aligned to exact minute boundaries")
    x = m1.copy()
    # Dukascopy M1 timestamps denote bar starts; shift to bar ends before
    # right-closed aggregation so the resulting M15 timestamp is its close.
    x.index = x.index + pd.Timedelta(minutes=1)
    grouped = x.resample("15min", label="right", closed="right")
    out = grouped.agg({
        "open": "first", "high": "max", "low": "min",
        "close": "last", "volume": lambda values: values.sum(min_count=1)
    })
    counts = grouped.close.count()
    return out.loc[counts == 15].dropna(subset=["open", "high", "low", "close"])


def load_macro_archive(macro_dir, pair):
    """Load normalized provider exports; never synthesize missing macro history."""
    root = Path(macro_dir)
    paths = {
        "releases": root / f"{pair}_releases.csv",
        "policy_rates": root / f"{pair}_policy_rates.csv",
        "calendar": root / f"{pair}_calendar.csv",
    }
    frames = {}
    hashes = {}
    for name, path in paths.items():
        if not path.is_file():
            raise FileNotFoundError(f"Fundamental training requires all three PIT archive files; missing {path}")
        raw = path.read_bytes()
        if not raw:
            raise ValueError(f"Macro archive is empty: {path}")
        hashes[name] = hashlib.sha256(raw).hexdigest()
        frames[name] = pd.read_csv(path)
        if frames[name].empty:
            raise ValueError(f"Macro archive has no rows: {path}")
    base, quote = (("EUR", "USD") if pair == "EURUSD" else ("GBP", "USD"))
    releases, rates, calendar = frames["releases"], frames["policy_rates"], frames["calendar"]
    required_release_fields = {
        "currency", "actual_available_at_utc", "consensus_snapshot_at_utc",
        "released_at_utc", "retrieved_at_utc", "point_in_time", "provider", "raw_record_hash",
    }
    if not required_release_fields.issubset(releases.columns):
        raise ValueError(f"Release archive lacks strict PIT/provenance fields: {sorted(required_release_fields-set(releases.columns))}")
    pit_flags = releases["point_in_time"].map(
        lambda value: value is True or str(value).strip().lower() in {"true", "1", "yes"}
    )
    if not pit_flags.all():
        raise ValueError(f"{pair}: release archive contains revised/non-PIT rows")
    if releases[["provider", "raw_record_hash"]].isna().any().any():
        raise ValueError(f"{pair}: release provider/hash provenance is incomplete")
    for currency in (base, quote):
        count = int((releases["currency"].astype(str).str.upper() == currency).sum())
        if count < 30:
            raise ValueError(f"{pair}: only {count} macro releases for {currency}; require at least 30 before training")
        rate_rows = rates[rates["currency"].astype(str).str.upper() == currency]
        if len(rate_rows) < 2 or not {"available_at_utc", "provider", "raw_record_hash"}.issubset(rate_rows.columns):
            raise ValueError(f"{pair}: insufficient PIT policy-rate history/provenance for {currency}")
        rate_times = pd.to_datetime(rate_rows["timestamp"], utc=True, errors="coerce").dropna()
        if len(rate_times) < 2 or (rate_times.max() - rate_times.min()).total_seconds() < 180 * 86400:
            raise ValueError(f"{pair}: policy-rate archive for {currency} must span at least 180 days")
        event_rows = calendar[calendar["currency"].astype(str).str.upper() == currency]
        if len(event_rows) < 10 or not {"observed_at_utc", "provider", "raw_record_hash"}.issubset(event_rows.columns):
            raise ValueError(f"{pair}: insufficient observed calendar history/provenance for {currency}")
    return frames, hashes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", nargs="+", choices=sorted(INSTRUMENTS), default=["EURUSD"])
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--payout", type=float, default=0.50, help="Research assumption only; default 50%%, not a broker quote")
    ap.add_argument("--expiry-bars", type=int, choices=[1], default=1)
    ap.add_argument("--neutral-move", type=float, default=0.0)
    ap.add_argument("--output", default="models_phoenix3")
    ap.add_argument("--macro-dir", default=None, help="Optional directory with PIT {PAIR}_releases.csv, _policy_rates.csv and _calendar.csv archives")
    a = ap.parse_args()
    if not 180 <= a.days <= 2000:
        raise ValueError("Training history must be 180–2,000 days")
    if not 0 < a.payout <= 1:
        raise ValueError("Payout must be between 0 and 1")
    if a.expiry_bars != 1:
        raise ValueError("PHOENIX production scope is fixed to a 15-minute expiry (one M15 bar)")
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    for pair in a.pairs:
        if pair not in INSTRUMENTS:
            raise ValueError(f"Unsupported non-OTC pair: {pair}")
        m1 = download_m1(pair, a.days)
        m15 = to_m15(m1)
        m15.to_csv(out / f"{pair}_source_m15.csv", index_label="timestamp")
        m1.to_csv(out / f"{pair}_source_m1.csv", index_label="timestamp")
        macro_kwargs = {}
        macro_hashes = {}
        if a.macro_dir:
            archives, macro_hashes = load_macro_archive(a.macro_dir, pair)
            macro_kwargs = {
                "macro_releases": archives["releases"],
                "macro_policy_rates": archives["policy_rates"],
                "macro_calendar": archives["calendar"],
                "macro_strict_pit": True,
            }
        report = research(
            pair, m15, payout=a.payout, expiry_bars=a.expiry_bars,
            neutral_move=a.neutral_move, output_dir=out,
            feed_type="DUKASCOPY_BID — STANDARD FX; NOT BROKER EXECUTION FEED",
            execution_m1=m1, entry_lead_seconds=60, expiry_minutes=15,
            **macro_kwargs
        )
        if macro_hashes:
            report["fundamental_intelligence"]["source_archive_sha256"] = macro_hashes
            (out / f"{pair}_report.json").write_text(__import__("json").dumps(report, indent=2, allow_nan=False))
        print(pair, report["test"], report.get("fundamental_intelligence"))


if __name__ == "__main__":
    main()

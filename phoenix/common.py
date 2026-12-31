from __future__ import annotations
import json, logging, pathlib
from datetime import datetime, timezone
import numpy as np
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parent.parent

def load_config():
    with open(ROOT / "config.json", "r", encoding="utf-8") as f:
        return json.load(f)

def setup_logging():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s UTC | %(levelname)s | %(message)s",
        handlers=[
            logging.FileHandler(ROOT / "phoenix.log", encoding="utf-8"),
            logging.StreamHandler()
        ]
    )

def utc_now():
    return datetime.now(timezone.utc)

def pip_size(pair, cfg):
    return float(cfg["pip_size"].get(pair, 0.0001))

def valid_ohlc(df):
    required = ["open", "high", "low", "close"]
    if df is None or df.empty or any(c not in df.columns for c in required):
        return False
    x = df[required].apply(pd.to_numeric, errors="coerce")
    good = (
        x.notna().all(axis=1)
        & (x["open"] > 0) & (x["high"] > 0)
        & (x["low"] > 0) & (x["close"] > 0)
        & (x["high"] >= x[["open","close","low"]].max(axis=1))
        & (x["low"] <= x[["open","close","high"]].min(axis=1))
    )
    return bool(good.any())

def clean_ohlc(df):
    x = df.copy()
    x.columns = [str(c).lower() for c in x.columns]
    x.index = pd.to_datetime(x.index, utc=True, errors="coerce")
    x = x.loc[~x.index.isna()].sort_index()
    x = x[~x.index.duplicated(keep="last")]
    for c in ["open","high","low","close"]:
        x[c] = pd.to_numeric(x[c], errors="coerce")
    x = x.dropna(subset=["open","high","low","close"])
    mask = (
        (x["open"] > 0) & (x["high"] > 0) & (x["low"] > 0) & (x["close"] > 0)
        & (x["high"] >= x[["open","close","low"]].max(axis=1))
        & (x["low"] <= x[["open","close","high"]].min(axis=1))
    )
    return x.loc[mask, ["open","high","low","close"]].copy()

def is_session(ts, cfg):
    ts = pd.Timestamp(ts).tz_convert("UTC")
    return ts.weekday() < 5 and cfg["session_start_utc"] <= ts.hour < cfg["session_end_utc"]

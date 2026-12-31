"""Pocket Option OTC-only data ingestion. No broker SSID is used."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pandas as pd

def _normalise_ohlc(frame):
    x=frame.copy()
    x.columns=[str(c).strip().lower() for c in x.columns]
    rename={"time_utc":"timestamp","time":"timestamp","datetime":"timestamp"}
    x=x.rename(columns=rename)
    if "timestamp" not in x.columns:
        raise ValueError("CSV needs time_utc or timestamp column")
    x["timestamp"]=pd.to_datetime(x["timestamp"],utc=True,errors="coerce")
    if x.timestamp.isna().any(): raise ValueError("Invalid candle timestamps")
    required={"open","high","low","close"}
    if not required.issubset(x.columns): raise ValueError(f"Missing OHLC fields: {sorted(required-set(x.columns))}")
    for c in required: x[c]=pd.to_numeric(x[c],errors="coerce")
    if "volume" in x.columns: x["volume"]=pd.to_numeric(x["volume"],errors="coerce")
    else: x["volume"]=float("nan")
    x=x.dropna(subset=["open","high","low","close"]).sort_values("timestamp")
    x=x.drop_duplicates("timestamp",keep="last").set_index("timestamp")
    if len(x)<1500: raise ValueError(f"Only {len(x)} valid candles; need at least 1,500")
    return x[["open","high","low","close","volume"]]

def load_otc_csv(path):
    """Load Verihold-style time_utc CSV or a PHOENIX UTC timestamp CSV."""
    frame=pd.read_csv(Path(path),comment="#")
    return _normalise_ohlc(frame)

def download_otc_history(symbols, days=365, timeframe=60, output_dir="data_otc"):
    """Download true Pocket Option OTC history using an OTCharts API key.

    OTCharts is independent/read-only, not an official Pocket Option API.
    Historical paging requires its Build plan or higher. Pocket Option candle
    times are UTC+2 and are converted to UTC before storage.
    """
    if not 1<=timeframe<=14400 or days<1: raise ValueError("Invalid timeframe or days")
    try:
        from otcharts import Client
    except ImportError as exc:
        raise RuntimeError("Install otcharts with: pip install otcharts") from exc
    client=Client()  # reads OTCHARTS_API_KEY from environment
    catalogue={i.symbol for i in client.symbols("otc")}
    out=Path(output_dir); out.mkdir(parents=True,exist_ok=True)
    since=int((datetime.now(timezone.utc)-timedelta(days=days)).timestamp())+7200
    results={}
    for symbol in symbols:
        if symbol not in catalogue:
            results[symbol]={"status":"not_in_otc_catalogue"}
            continue
        bars=list(client.history("otc",symbol,tf=timeframe,since=since,page=1500))
        bars.reverse()  # history yields newest first
        if len(bars)<1500:
            results[symbol]={"status":"insufficient_history","bars":len(bars)}
            continue
        frame=pd.DataFrame([{"timestamp":datetime.fromtimestamp(b.time-7200,tz=timezone.utc),
            "open":b.open,"high":b.high,"low":b.low,"close":b.close} for b in bars])
        data=_normalise_ohlc(frame)
        target=out/f"{symbol}_{timeframe}s_otc.csv"
        data.to_csv(target,index_label="timestamp")
        results[symbol]={"status":"downloaded","bars":len(data),"file":str(target),
                         "start":str(data.index[0]),"end":str(data.index[-1])}
    return results

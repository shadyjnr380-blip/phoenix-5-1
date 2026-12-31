from __future__ import annotations
import numpy as np
import pandas as pd

FEATURES = [
    "ret1", "ret2", "ret4", "ret8", "ret16", "ret32",
    "range_atr", "body_atr", "upper_wick_atr", "lower_wick_atr",
    "atr_pct", "realized_vol", "volatility_ratio",
    "ema_gap_8_21", "ema_gap_21_55", "ema_slope",
    "rsi", "momentum", "breakout_up", "breakout_down",
    "volume_z", "volume_change", "hour_sin", "hour_cos",
    "weekday_sin", "weekday_cos"
]

def make_features(m15: pd.DataFrame) -> pd.DataFrame:
    required = {"open", "high", "low", "close", "volume"}
    if not required.issubset(m15.columns):
        raise ValueError(f"Missing columns: {sorted(required-set(m15.columns))}")
    if not isinstance(m15.index, pd.DatetimeIndex) or m15.index.tz is None:
        raise ValueError("Index must be timezone-aware")
    x = m15.sort_index().copy()
    if x.index.has_duplicates or not x.index.is_monotonic_increasing:
        raise ValueError("Timestamps must be unique and increasing")
    for c in required:
        x[c] = pd.to_numeric(x[c], errors="coerce")
    if (x[["open","high","low","close"]] <= 0).any().any():
        raise ValueError("OHLC prices must be positive")
    if (x.high < x[["open","low","close"]].max(axis=1)).any():
        raise ValueError("Invalid high values")
    if (x.low > x[["open","high","close"]].min(axis=1)).any():
        raise ValueError("Invalid low values")

    prev = x.close.shift(1)
    tr = pd.concat([(x.high-x.low), (x.high-prev).abs(), (x.low-prev).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1/14, adjust=False, min_periods=14).mean().replace(0,np.nan)
    ret = x.close.pct_change()
    ema8 = x.close.ewm(span=8, adjust=False, min_periods=8).mean()
    ema21 = x.close.ewm(span=21, adjust=False, min_periods=21).mean()
    ema55 = x.close.ewm(span=55, adjust=False, min_periods=55).mean()
    rsi_up = ret.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    rsi_dn = (-ret.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    rsi = 100 - 100/(1+rsi_up/rsi_dn.replace(0,np.nan))
    vol = ret.rolling(32, min_periods=16).std()
    vmean = x.volume.rolling(64, min_periods=32).mean()
    vstd = x.volume.rolling(64, min_periods=32).std().replace(0,np.nan)

    f = pd.DataFrame(index=x.index)
    for n in (1,2,4,8,16,32):
        f[f"ret{n}"] = x.close.pct_change(n)
    f["range_atr"] = (x.high-x.low)/atr
    f["body_atr"] = (x.close-x.open)/atr
    f["upper_wick_atr"] = (x.high-x[["open","close"]].max(axis=1))/atr
    f["lower_wick_atr"] = (x[["open","close"]].min(axis=1)-x.low)/atr
    f["atr_pct"] = atr/x.close
    f["realized_vol"] = vol
    f["volatility_ratio"] = vol/vol.rolling(96,min_periods=48).median()
    f["ema_gap_8_21"] = (ema8-ema21)/atr
    f["ema_gap_21_55"] = (ema21-ema55)/atr
    f["ema_slope"] = ema21.diff(4)/atr
    f["rsi"] = rsi/100
    f["momentum"] = x.close.pct_change(8)/(vol*np.sqrt(8))
    f["breakout_up"] = (x.close-x.high.shift(1).rolling(20).max())/atr
    f["breakout_down"] = (x.low.shift(1).rolling(20).min()-x.close)/atr
    f["volume_z"] = ((x.volume-vmean)/vstd).fillna(0)
    f["volume_change"] = x.volume.pct_change().replace([np.inf,-np.inf],np.nan).fillna(0)
    hour = x.index.hour+x.index.minute/60
    f["hour_sin"],f["hour_cos"] = np.sin(2*np.pi*hour/24),np.cos(2*np.pi*hour/24)
    wd = x.index.day_of_week
    f["weekday_sin"],f["weekday_cos"] = np.sin(2*np.pi*wd/5),np.cos(2*np.pi*wd/5)
    return f.replace([np.inf,-np.inf],np.nan)

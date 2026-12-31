from __future__ import annotations
import numpy as np
import pandas as pd

FEATURES = [
    "ret1", "ret4", "ret16", "ret64", "ema_gap", "ema_slope",
    "rsi", "atr_pct", "adx_proxy", "breakout_up", "breakout_down",
    "body_atr", "upper_wick_atr", "lower_wick_atr",
    "h1_trend", "h4_trend", "h1_ret", "h4_ret",
    "hour_sin", "hour_cos", "weekday",
]

def _resample_complete(m1: pd.DataFrame, minutes: int) -> pd.DataFrame:
    x = m1[["open","high","low","close"]].copy()
    x.index = pd.DatetimeIndex(x.index) + pd.Timedelta(minutes=1)
    rule = f"{minutes}min"
    o = x.resample(rule, label="right", closed="right").agg(
        {"open":"first","high":"max","low":"min","close":"last"}
    )
    counts = x["close"].resample(rule, label="right", closed="right").count()
    # Require the exact expected minute count, not just a nonempty candle.
    o = o.loc[counts == minutes]
    return o.dropna()

def _indicators(x: pd.DataFrame) -> pd.DataFrame:
    z = x.copy()
    prev = z.close.shift()
    tr = pd.concat([
        z.high-z.low, (z.high-prev).abs(), (z.low-prev).abs()
    ], axis=1).max(axis=1)
    z["atr"] = tr.ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    z["ema20"] = z.close.ewm(span=20, adjust=False, min_periods=20).mean()
    z["ema50"] = z.close.ewm(span=50, adjust=False, min_periods=50).mean()
    delta = z.close.diff()
    up = delta.clip(lower=0).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    dn = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False, min_periods=14).mean()
    rs = up / dn.replace(0, np.nan)
    z["rsi"] = (100 - 100/(1+rs)).fillna(50)
    plus_dm = z.high.diff()
    minus_dm = -z.low.diff()
    plus_dm = plus_dm.where((plus_dm > minus_dm) & (plus_dm > 0), 0.0)
    minus_dm = minus_dm.where((minus_dm > plus_dm) & (minus_dm > 0), 0.0)
    pdi = 100 * plus_dm.ewm(alpha=1/14, adjust=False).mean() / z.atr.replace(0,np.nan)
    mdi = 100 * minus_dm.ewm(alpha=1/14, adjust=False).mean() / z.atr.replace(0,np.nan)
    z["adx_proxy"] = (100*(pdi-mdi).abs()/(pdi+mdi).replace(0,np.nan)).ewm(
        alpha=1/14, adjust=False
    ).mean().fillna(0)
    return z

def make_features(m1: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(m1.index, pd.DatetimeIndex):
        raise ValueError("M1 data must use a DatetimeIndex")
    if m1.index.tz is None:
        raise ValueError("M1 timestamps must be timezone-aware")
    x = m1.sort_index()
    if x.index.has_duplicates or not x.index.is_monotonic_increasing:
        raise ValueError("M1 timestamps must be unique and sorted")
    m15 = _indicators(_resample_complete(x, 15))
    h1 = _indicators(_resample_complete(x, 60))
    h4 = _indicators(_resample_complete(x, 240))
    if min(len(m15), len(h1), len(h4)) < 30:
        raise ValueError("Not enough complete M15/H1/H4 candles")
    h1f = pd.DataFrame({
        "h1_trend": np.sign(h1.close-h1.ema50),
        "h1_ret": h1.close.pct_change(4),
    }, index=h1.index)
    h4f = pd.DataFrame({
        "h4_trend": np.sign(h4.close-h4.ema50),
        "h4_ret": h4.close.pct_change(2),
    }, index=h4.index)
    f = pd.merge_asof(m15.sort_index(), h1f.sort_index(),
                      left_index=True, right_index=True, direction="backward")
    f = pd.merge_asof(f.sort_index(), h4f.sort_index(),
                      left_index=True, right_index=True, direction="backward")
    atr = f.atr.replace(0,np.nan)
    f["ret1"] = f.close.pct_change()
    f["ret4"] = f.close.pct_change(4)
    f["ret16"] = f.close.pct_change(16)
    f["ret64"] = f.close.pct_change(64)
    f["ema_gap"] = (f.ema20-f.ema50)/atr
    f["ema_slope"] = f.ema20.diff(4)/atr
    f["atr_pct"] = f.atr/f.close
    f["breakout_up"] = (f.close-f.high.shift(1).rolling(20).max())/atr
    f["breakout_down"] = (f.low.shift(1).rolling(20).min()-f.close)/atr
    f["body_atr"] = (f.close-f.open)/atr
    f["upper_wick_atr"] = (f.high-f[["open","close"]].max(axis=1))/atr
    f["lower_wick_atr"] = (f[["open","close"]].min(axis=1)-f.low)/atr
    f["hour_sin"] = np.sin(2*np.pi*(f.index.hour+f.index.minute/60)/24)
    f["hour_cos"] = np.cos(2*np.pi*(f.index.hour+f.index.minute/60)/24)
    f["weekday"] = f.index.dayofweek/4.0
    f = f.replace([np.inf,-np.inf],np.nan)
    return f

import numpy as np
import pandas as pd
from .indicators import enrich_timeframe

FEATURES = [
    "rsi_norm", "macd_atr", "adx_norm", "atr_pct", "bb_z",
    "ret_1", "ret_4", "ret_16", "body_atr", "upper_wick_atr",
    "lower_wick_atr", "h1_trend", "h4_trend", "h1_rsi_norm",
    "h4_rsi_norm", "session_sin", "session_cos", "weekday"
]

def make_features(timeframes):
    m15 = enrich_timeframe(timeframes["M15"])
    h1 = enrich_timeframe(timeframes["H1"])
    h4 = enrich_timeframe(timeframes["H4"])

    h1f = pd.DataFrame(index=h1.index)
    h1f["h1_trend"] = np.sign(h1.close-h1.ema200)
    h1f["h1_rsi_norm"] = h1.rsi/100.0

    h4f = pd.DataFrame(index=h4.index)
    h4f["h4_trend"] = np.sign(h4.close-h4.ema200)
    h4f["h4_rsi_norm"] = h4.rsi/100.0

    x = pd.merge_asof(m15.sort_index(), h1f.sort_index(),
                      left_index=True, right_index=True, direction="backward")
    x = pd.merge_asof(x.sort_index(), h4f.sort_index(),
                      left_index=True, right_index=True, direction="backward")

    atr_safe = x.atr.replace(0, np.nan)
    x["rsi_norm"] = x.rsi/100.0
    x["macd_atr"] = x.macd_hist/atr_safe
    x["adx_norm"] = x.adx/100.0
    x["atr_pct"] = x.atr/x.close
    x["ret_1"] = x.close.pct_change(1)
    x["ret_4"] = x.close.pct_change(4)
    x["ret_16"] = x.close.pct_change(16)
    x["bb_z"] = x.bb_z.clip(-5,5)
    x["body_atr"] = (x.close-x.open)/atr_safe
    x["upper_wick_atr"] = (x.high-x[["open","close"]].max(axis=1))/atr_safe
    x["lower_wick_atr"] = (x[["open","close"]].min(axis=1)-x.low)/atr_safe
    hour = x.index.hour + x.index.minute/60
    x["session_sin"] = np.sin(2*np.pi*hour/24)
    x["session_cos"] = np.cos(2*np.pi*hour/24)
    x["weekday"] = x.index.dayofweek/4.0

    x = x.replace([np.inf,-np.inf],np.nan)
    return x

def make_labels(df, horizon=32, reward_atr=3.0, risk_atr=1.5):
    """
    Binary directional outcome label:
    1 = upside barrier reached first; 0 = downside barrier reached first.
    Entry is next M15 open. Same-bar double touch is conservatively 0.
    Ambiguous no-touch outcomes are NaN and excluded.
    """
    labels = pd.Series(np.nan, index=df.index, dtype=float)
    n = len(df)
    for i in range(n-horizon-1):
        atr = df.atr.iloc[i]
        if not np.isfinite(atr) or atr <= 0:
            continue
        entry = float(df.open.iloc[i+1])
        up = entry + reward_atr*atr
        dn = entry - risk_atr*atr
        outcome = None
        for j in range(i+1, min(i+1+horizon, n)):
            hi = float(df.high.iloc[j])
            lo = float(df.low.iloc[j])
            up_hit = hi >= up
            dn_hit = lo <= dn
            if up_hit and dn_hit:
                outcome = 0.0
                break
            if up_hit:
                outcome = 1.0
                break
            if dn_hit:
                outcome = 0.0
                break
        if outcome is not None:
            labels.iloc[i] = outcome
    return labels

import numpy as np
import pandas as pd

def ema(s, n):
    return s.ewm(span=n, adjust=False, min_periods=n).mean()

def rsi(s, n=14):
    d = s.diff()
    up = d.clip(lower=0)
    dn = -d.clip(upper=0)
    ag = up.ewm(alpha=1/n, adjust=False, min_periods=n).mean()
    al = dn.ewm(alpha=1/n, adjust=False, min_periods=n).mean()
    rs = ag / al.replace(0, np.nan)
    out = 100 - 100/(1+rs)
    out = out.mask((al == 0) & (ag > 0), 100)
    out = out.mask((ag == 0) & (al > 0), 0)
    return out

def atr(df, n=14):
    pc = df.close.shift(1)
    tr = pd.concat([
        df.high-df.low, (df.high-pc).abs(), (df.low-pc).abs()
    ], axis=1).max(axis=1)
    return tr.ewm(alpha=1/n, adjust=False, min_periods=n).mean()

def adx(df, n=14):
    up = df.high.diff()
    down = -df.low.diff()
    plus_dm = up.where((up > down) & (up > 0), 0.0)
    minus_dm = down.where((down > up) & (down > 0), 0.0)
    a = atr(df, n).replace(0, np.nan)
    plus_di = 100 * plus_dm.ewm(alpha=1/n, adjust=False).mean()/a
    minus_di = 100 * minus_dm.ewm(alpha=1/n, adjust=False).mean()/a
    dx = 100*(plus_di-minus_di).abs()/(plus_di+minus_di).replace(0,np.nan)
    return dx.ewm(alpha=1/n, adjust=False, min_periods=n).mean()

def macd(s):
    m = ema(s, 12) - ema(s, 26)
    sig = m.ewm(span=9, adjust=False, min_periods=9).mean()
    return m, sig, m-sig

def bollinger_z(s, n=20):
    mean = s.rolling(n).mean()
    sd = s.rolling(n).std(ddof=0).replace(0, np.nan)
    return (s-mean)/sd

def enrich_timeframe(df):
    x = df.copy()
    x["ema20"] = ema(x.close,20)
    x["ema50"] = ema(x.close,50)
    x["ema200"] = ema(x.close,200)
    x["rsi"] = rsi(x.close)
    x["macd"], x["macd_signal"], x["macd_hist"] = macd(x.close)
    x["atr"] = atr(x)
    x["adx"] = adx(x)
    x["bb_z"] = bollinger_z(x.close)
    return x

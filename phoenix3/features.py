from __future__ import annotations
import numpy as np
import pandas as pd

FEATURES = [
    "ret1","ret2","ret4","ret8","ret16","ret32",
    "range_atr","body_atr","upper_wick_atr","lower_wick_atr",
    "atr_pct","realized_vol","volatility_ratio",
    "ema_gap_8_21","ema_gap_21_55","ema_slope",
    "rsi","momentum","breakout_up","breakout_down",
    "volume_z","volume_change","volume_available",
    "macd_atr","macd_signal_atr","cci_norm","ao_atr","psar_distance_atr",
    "hour_sin","hour_cos","weekday_sin","weekday_cos",
    "m1_ret_5","m1_ret_15","m1_realized_vol_15","m1_efficiency_15",
    "m1_up_fraction_15","m1_volatility_ratio","m1_range_atr_15",
    "m1_close_location_15","m1_tick_volume_z","m1_tick_volume_available"
]


def _m1_microstructure_features(m15: pd.DataFrame, m1: pd.DataFrame | None,
                                atr: pd.Series) -> pd.DataFrame:
    names = [
        "m1_ret_5","m1_ret_15","m1_realized_vol_15","m1_efficiency_15",
        "m1_up_fraction_15","m1_volatility_ratio","m1_range_atr_15",
        "m1_close_location_15","m1_tick_volume_z","m1_tick_volume_available"
    ]
    out = pd.DataFrame(0.0, index=m15.index, columns=names)
    if m1 is None:
        return out
    required = {"open","high","low","close"}
    if not required.issubset(m1.columns):
        raise ValueError(f"M1 microstructure data missing columns: {sorted(required-set(m1.columns))}")
    if not isinstance(m1.index,pd.DatetimeIndex) or m1.index.tz is None:
        raise ValueError("M1 microstructure index must be timezone-aware")
    if m1.index.has_duplicates or not m1.index.is_monotonic_increasing:
        raise ValueError("M1 microstructure timestamps must be unique and increasing")
    if ((m1.index.second != 0) | (m1.index.microsecond != 0)).any():
        raise ValueError("M1 microstructure timestamps must align to exact minute boundaries")
    x=m1.copy()
    for col in required:
        x[col]=pd.to_numeric(x[col],errors="coerce")
    if not np.isfinite(x[list(required)].to_numpy()).all():
        raise ValueError("M1 microstructure OHLC values must be finite")
    if (x[["open","high","low","close"]]<=0).any().any():
        raise ValueError("M1 microstructure OHLC prices must be positive")
    if (x.high<x[["open","low","close"]].max(axis=1)).any() or (x.low>x[["open","high","close"]].min(axis=1)).any():
        raise ValueError("Invalid M1 microstructure OHLC envelope")
    # Source timestamps are bar starts. Shift to close times to prevent lookahead.
    x.index=x.index+pd.Timedelta(minutes=1)
    close=x.close
    log_return=np.log(close).diff()
    def roll(series, minutes, min_periods=None):
        return series.rolling(f"{minutes}min",closed="right",
                              min_periods=minutes if min_periods is None else min_periods)
    count=roll(close,15).count()
    ret5=roll(log_return,5).sum()
    ret15=roll(log_return,15).sum()
    rv15=roll(log_return,15).std()*np.sqrt(15)
    abs_move=roll(log_return.abs(),15).sum()
    efficiency=ret15.abs()/abs_move.replace(0,np.nan)
    up_fraction=roll((log_return>0).astype(float),15).mean()
    rv5=roll(log_return,5).std()
    rv15_raw=roll(log_return,15).std()
    vol_ratio=rv5/rv15_raw.replace(0,np.nan)
    range_sum=roll((x.high-x.low),15).sum()
    high15=roll(x.high,15).max()
    low15=roll(x.low,15).min()
    span=(high15-low15).replace(0,np.nan)
    values=pd.DataFrame(index=x.index)
    values["m1_ret_5"]=ret5
    values["m1_ret_15"]=ret15
    values["m1_realized_vol_15"]=rv15
    values["m1_efficiency_15"]=efficiency
    values["m1_up_fraction_15"]=up_fraction
    values["m1_volatility_ratio"]=vol_ratio
    atr_at_close=atr.reindex(m15.index).reindex(x.index,method="ffill")
    values["m1_range_atr_15"]=range_sum/atr_at_close.replace(0,np.nan)
    values["m1_close_location_15"]=(close-low15)/span
    if "volume" in x.columns and pd.to_numeric(x["volume"],errors="coerce").notna().any():
        volume=pd.to_numeric(x["volume"],errors="coerce")
        mean=roll(volume,60,min_periods=30).mean()
        std=roll(volume,60,min_periods=30).std().replace(0,np.nan)
        values["m1_tick_volume_z"]=((volume-mean)/std).replace([np.inf,-np.inf],np.nan).fillna(0.0)
        values["m1_tick_volume_available"]=volume.notna().astype(float)
    else:
        values["m1_tick_volume_z"]=0.0
        values["m1_tick_volume_available"]=0.0
    aligned=values.reindex(m15.index)
    complete=count.reindex(m15.index).eq(15)
    aligned.loc[~complete,names]=np.nan
    no_volume=aligned["m1_tick_volume_available"].isna() & complete
    aligned.loc[no_volume,"m1_tick_volume_z"]=0.0
    aligned.loc[no_volume,"m1_tick_volume_available"]=0.0
    return aligned[names]


def make_features(m15: pd.DataFrame, execution_m1: pd.DataFrame | None = None) -> pd.DataFrame:
    required={"open","high","low","close"}
    if not required.issubset(m15.columns):
        raise ValueError(f"Missing columns: {sorted(required-set(m15.columns))}")
    if not isinstance(m15.index,pd.DatetimeIndex) or m15.index.tz is None:
        raise ValueError("Index must be timezone-aware")
    x=m15.sort_index().copy()
    if x.index.has_duplicates or not x.index.is_monotonic_increasing:
        raise ValueError("Timestamps must be unique and increasing")
    for c in required: x[c]=pd.to_numeric(x[c],errors="coerce")
    volume_available="volume" in x.columns and pd.to_numeric(x.get("volume"),errors="coerce").notna().any()
    if volume_available: x["volume"]=pd.to_numeric(x["volume"],errors="coerce")
    else: x["volume"]=np.nan
    if (x[["open","high","low","close"]]<=0).any().any(): raise ValueError("OHLC prices must be positive")
    if (x.high<x[["open","low","close"]].max(axis=1)).any(): raise ValueError("Invalid high values")
    if (x.low>x[["open","high","close"]].min(axis=1)).any(): raise ValueError("Invalid low values")
    prev=x.close.shift(1)
    tr=pd.concat([(x.high-x.low),(x.high-prev).abs(),(x.low-prev).abs()],axis=1).max(axis=1)
    atr=tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean().replace(0,np.nan)
    ret=x.close.pct_change()
    ema8=x.close.ewm(span=8,adjust=False,min_periods=8).mean()
    ema21=x.close.ewm(span=21,adjust=False,min_periods=21).mean()
    ema55=x.close.ewm(span=55,adjust=False,min_periods=55).mean()
    up=ret.clip(lower=0).ewm(alpha=1/14,adjust=False).mean()
    dn=(-ret.clip(upper=0)).ewm(alpha=1/14,adjust=False).mean()
    rsi=100-100/(1+up/dn.replace(0,np.nan))
    vol=ret.rolling(32,min_periods=16).std()
    f=pd.DataFrame(index=x.index)
    for n in (1,2,4,8,16,32): f[f"ret{n}"]=x.close.pct_change(n)
    f["range_atr"]=(x.high-x.low)/atr
    f["body_atr"]=(x.close-x.open)/atr
    f["upper_wick_atr"]=(x.high-x[["open","close"]].max(axis=1))/atr
    f["lower_wick_atr"]=(x[["open","close"]].min(axis=1)-x.low)/atr
    f["atr_pct"]=atr/x.close
    f["realized_vol"]=vol
    f["volatility_ratio"]=vol/vol.rolling(96,min_periods=48).median()
    f["ema_gap_8_21"]=(ema8-ema21)/atr
    f["ema_gap_21_55"]=(ema21-ema55)/atr
    f["ema_slope"]=ema21.diff(4)/atr
    f["rsi"]=rsi/100
    f["momentum"]=x.close.pct_change(8)/(vol*np.sqrt(8))
    f["breakout_up"]=(x.close-x.high.shift(1).rolling(20).max())/atr
    f["breakout_down"]=(x.low.shift(1).rolling(20).min()-x.close)/atr
    if volume_available:
        vm=x.volume.rolling(64,min_periods=32).mean()
        vs=x.volume.rolling(64,min_periods=32).std().replace(0,np.nan)
        f["volume_z"]=((x.volume-vm)/vs).replace([np.inf,-np.inf],np.nan).fillna(0)
        f["volume_change"]=x.volume.pct_change().replace([np.inf,-np.inf],np.nan).fillna(0)
        f["volume_available"]=x.volume.notna().astype(float)
    else:
        f["volume_z"]=0.0; f["volume_change"]=0.0; f["volume_available"]=0.0
    e12=x.close.ewm(span=12,adjust=False,min_periods=12).mean()
    e26=x.close.ewm(span=26,adjust=False,min_periods=26).mean()
    macd=e12-e26
    f["macd_atr"]=macd/atr
    f["macd_signal_atr"]=macd.ewm(span=9,adjust=False,min_periods=9).mean()/atr
    typical=(x.high+x.low+x.close)/3
    tmean=typical.rolling(20,min_periods=20).mean()
    tdev=typical.rolling(20,min_periods=20).apply(lambda z: np.mean(np.abs(z-z.mean())),raw=True)
    f["cci_norm"]=((typical-tmean)/(0.015*tdev.replace(0,np.nan))).clip(-300,300)/300
    f["ao_atr"]=(x.close.rolling(5,min_periods=5).mean()-x.close.rolling(34,min_periods=34).mean())/atr
    sar=np.full(len(x),np.nan); highs=x.high.to_numpy(); lows=x.low.to_numpy()
    if len(x)>2:
        bull=x.close.iloc[1]>=x.close.iloc[0]
        ep=highs[0] if bull else lows[0]; sar[1]=lows[0] if bull else highs[0]; af=.02
        for i in range(2,len(x)):
            prior=sar[i-1]
            if bull:
                value=min(prior+af*(ep-prior),lows[i-1],lows[i-2])
                if lows[i]<value: bull=False; value=ep; ep=lows[i]; af=.02
                elif highs[i]>ep: ep=highs[i]; af=min(.20,af+.02)
            else:
                value=max(prior+af*(ep-prior),highs[i-1],highs[i-2])
                if highs[i]>value: bull=True; value=ep; ep=highs[i]; af=.02
                elif lows[i]<ep: ep=lows[i]; af=min(.20,af+.02)
            sar[i]=value
    f["psar_distance_atr"]=(x.close.to_numpy()-sar)/atr.to_numpy()
    hour=x.index.hour+x.index.minute/60
    f["hour_sin"],f["hour_cos"]=np.sin(2*np.pi*hour/24),np.cos(2*np.pi*hour/24)
    wd=x.index.day_of_week
    f["weekday_sin"],f["weekday_cos"]=np.sin(2*np.pi*wd/5),np.cos(2*np.pi*wd/5)
    micro=_m1_microstructure_features(x,execution_m1,atr)
    f[micro.columns]=micro
    return f.replace([np.inf,-np.inf],np.nan)

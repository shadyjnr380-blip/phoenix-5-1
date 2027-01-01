from __future__ import annotations
import numpy as np
import pandas as pd

FEATURES = [
    "ret1","ret2","ret4","ret8","ret16","ret32","ret64","ret96","ret192",
    "range_atr","body_atr","upper_wick_atr","lower_wick_atr",
    "atr_pct","realized_vol","volatility_ratio",
    "ema_gap_8_21","ema_gap_21_55","ema_slope","ema_gap_55_200","ema_slope_55",
    "rsi","momentum","breakout_up","breakout_down",
    "volume_z","volume_change","volume_available",
    "macd_atr","macd_signal_atr","cci_norm","ao_atr","psar_distance_atr",
    "rsi_slope_3","rsi_slope_6","rsi_cross_up_30","rsi_cross_down_70",
    "rsi_above_50","rsi_below_50","rsi_oversold","rsi_overbought",
    "adx_14","plus_di_14","minus_di_14","stoch_k_14","stoch_d_3",
    "bb_percent_b","bb_width","williams_r_14","donchian_position_20",
    "candle_doji","candle_dragonfly_doji","candle_gravestone_doji",
    "candle_hammer_shape","candle_inverted_hammer_shape","candle_shooting_star_shape",
    "candle_hanging_man_shape","candle_bullish_engulfing","candle_bearish_engulfing",
    "candle_bullish_harami","candle_bearish_harami","candle_piercing_line",
    "candle_dark_cloud_cover","candle_morning_star","candle_evening_star",
    "candle_bullish_marubozu","candle_bearish_marubozu","candle_inside_bar",
    "candle_outside_bar","candle_three_white_soldiers","candle_three_black_crows",
    "candle_tweezer_bottom","candle_tweezer_top",
    "regime_trend_efficiency_20","regime_trend_efficiency_96","regime_volatility_ratio_20","regime_volatility_ratio_96","regime_directional_bias","regime_trend_strength","regime_range_compression","structure_distance_prior_high_20_atr","structure_distance_prior_low_20_atr","structure_distance_prior_high_50_atr","structure_distance_prior_low_50_atr","structure_distance_prior_high_96_atr","structure_distance_prior_low_96_atr","structure_break_up_20","structure_break_down_20","structure_break_up_50","structure_break_down_50","structure_break_up_96","structure_break_down_96","structure_sweep_high_20","structure_sweep_low_20","candle_hammer_context","candle_hanging_man_context","candle_inverted_hammer_context","candle_shooting_star_context",
    "hour_sin","hour_cos","weekday_sin","weekday_cos",
    "m1_ret_5","m1_ret_15","m1_realized_vol_15","m1_efficiency_15",
    "m1_up_fraction_15","m1_volatility_ratio","m1_range_atr_15",
    "m1_close_location_15","m1_tick_volume_z","m1_tick_volume_available"
]

# Ordered historical context for the temporal-window challenger. Each lag is
# strictly from a previously completed M15 feature row; no future values enter.
TEMPORAL_CONTEXT_BASE = (
    "ret1", "ret4", "ret8", "realized_vol", "ema_gap_8_21",
    "rsi", "adx_14", "m1_ret_5", "m1_efficiency_15",
    "regime_trend_efficiency_20",
)
TEMPORAL_CONTEXT_LAGS = (1, 2, 4, 8)
TEMPORAL_CONTEXT_FEATURES = tuple(
    f"{name}_lag{lag}"
    for lag in TEMPORAL_CONTEXT_LAGS
    for name in TEMPORAL_CONTEXT_BASE
)
FEATURES += list(TEMPORAL_CONTEXT_FEATURES)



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



ADVANCED_EDGE_FEATURES = [
    "pa_close_location",
    "pa_body_fraction",
    "pa_upper_wick_fraction",
    "pa_lower_wick_fraction",
    "pa_signed_displacement_atr",
    "pa_range_expansion_20",
    "pa_atr_compression_96",
    "pa_bullish_fvg_atr",
    "pa_bearish_fvg_atr",
    "pa_fvg_balance_atr",
    "liquidity_sweep_high_20_depth_atr",
    "liquidity_sweep_low_20_depth_atr",
    "liquidity_sweep_high_50_depth_atr",
    "liquidity_sweep_low_50_depth_atr",
    "liquidity_sweep_high_96_depth_atr",
    "liquidity_sweep_low_96_depth_atr",
    "liquidity_sweep_high_rejection_20",
    "liquidity_sweep_low_rejection_20",
    "liquidity_equal_high_count_20",
    "liquidity_equal_low_count_20",
    "liquidity_nearest_high_pool_atr",
    "liquidity_nearest_low_pool_atr",
    "htf_prev_day_high_distance_atr",
    "htf_prev_day_low_distance_atr",
    "htf_prev_day_range_atr",
    "htf_prev_week_high_distance_atr",
    "htf_prev_week_low_distance_atr",
    "htf_prev_week_range_atr",
    "htf_sweep_prev_day_high",
    "htf_sweep_prev_day_low",
    "htf_sweep_prev_week_high",
    "htf_sweep_prev_week_low",
    "session_asia",
    "session_london",
    "session_new_york",
    "session_london_new_york_overlap",
    "session_london_open_first_hour",
    "session_new_york_open_first_hour",
    "session_london_fix_window"
]
FEATURES += ADVANCED_EDGE_FEATURES


def _advanced_edge_features(x: pd.DataFrame, atr: pd.Series) -> pd.DataFrame:
    """Causal price-action, liquidity-proxy, HTF-level and session features.

    OHLC-derived sweep/FVG values are proxies, not actual dealer order flow or
    exchange order-book data. All reference highs/lows are shifted so the
    current bar cannot define its own liquidity level.
    """
    out = pd.DataFrame(index=x.index)
    candle_range = (x.high - x.low).replace(0, np.nan)
    body = x.close - x.open
    out["pa_close_location"] = ((x.close - x.low) / candle_range).clip(0, 1)
    out["pa_body_fraction"] = (body.abs() / candle_range).clip(0, 1)
    out["pa_upper_wick_fraction"] = ((x.high - x[["open", "close"]].max(axis=1)) / candle_range).clip(0, 1)
    out["pa_lower_wick_fraction"] = ((x[["open", "close"]].min(axis=1) - x.low) / candle_range).clip(0, 1)
    out["pa_signed_displacement_atr"] = body / atr.replace(0, np.nan)
    prior_range = candle_range.shift(1)
    range_base = prior_range.rolling(20, min_periods=15).median().replace(0, np.nan)
    out["pa_range_expansion_20"] = candle_range / range_base
    atr_base = atr.shift(1).rolling(96, min_periods=48).median().replace(0, np.nan)
    out["pa_atr_compression_96"] = atr / atr_base

    # Three-candle imbalance / fair-value-gap proxy; measured in current ATR.
    out["pa_bullish_fvg_atr"] = ((x.low - x.high.shift(2)).clip(lower=0)) / atr
    out["pa_bearish_fvg_atr"] = ((x.low.shift(2) - x.high).clip(lower=0)) / atr
    out["pa_fvg_balance_atr"] = out["pa_bullish_fvg_atr"] - out["pa_bearish_fvg_atr"]

    for window in (20, 50, 96):
        prior_high = x.high.shift(1).rolling(window, min_periods=window).max()
        prior_low = x.low.shift(1).rolling(window, min_periods=window).min()
        out[f"liquidity_sweep_high_{window}_depth_atr"] = ((x.high - prior_high).clip(lower=0) / atr)
        out[f"liquidity_sweep_low_{window}_depth_atr"] = ((prior_low - x.low).clip(lower=0) / atr)
        if window == 20:
            out["liquidity_sweep_high_rejection_20"] = ((x.high > prior_high) & (x.close < prior_high)).astype(float)
            out["liquidity_sweep_low_rejection_20"] = ((x.low < prior_low) & (x.close > prior_low)).astype(float)

    # Count prior touches around rolling liquidity pools, never including the
    # current bar. A 0.10 ATR tolerance avoids raw-pip thresholds across pairs.
    prior_atr = atr.shift(1)
    highs = x.high.shift(1)
    lows = x.low.shift(1)
    prior_high20 = highs.rolling(20, min_periods=20).max()
    prior_low20 = lows.rolling(20, min_periods=20).min()
    high_hits = highs.sub(prior_high20, axis=0).abs().le(0.10 * prior_atr)
    low_hits = lows.sub(prior_low20, axis=0).abs().le(0.10 * prior_atr)
    out["liquidity_equal_high_count_20"] = high_hits.astype(float).rolling(20, min_periods=20).sum()
    out["liquidity_equal_low_count_20"] = low_hits.astype(float).rolling(20, min_periods=20).sum()
    out["liquidity_nearest_high_pool_atr"] = (prior_high20 - x.close) / atr
    out["liquidity_nearest_low_pool_atr"] = (x.close - prior_low20) / atr

    # Previous completed UTC day/week extremes. Grouping by candle start date
    # and shifting the grouped levels prevents today's/this week's future highs
    # from leaking into earlier intraday predictions.
    day_key = x.index.normalize()
    daily = x.groupby(day_key).agg(day_high=("high", "max"), day_low=("low", "min"))
    daily["prev_high"] = daily["day_high"].shift(1)
    daily["prev_low"] = daily["day_low"].shift(1)
    daily["prev_range"] = daily["prev_high"] - daily["prev_low"]
    day_lookup = pd.DataFrame({"day": day_key}, index=x.index)["day"]
    prev_day_high = pd.Series(day_lookup.map(daily["prev_high"]).to_numpy(), index=x.index)
    prev_day_low = pd.Series(day_lookup.map(daily["prev_low"]).to_numpy(), index=x.index)
    prev_day_range = prev_day_high - prev_day_low
    out["htf_prev_day_high_distance_atr"] = (prev_day_high - x.close) / atr
    out["htf_prev_day_low_distance_atr"] = (x.close - prev_day_low) / atr
    out["htf_prev_day_range_atr"] = prev_day_range / atr
    out["htf_prev_day_levels_available"] = prev_day_high.notna().astype(float)
    out["htf_sweep_prev_day_high"] = ((x.high > prev_day_high) & (x.close < prev_day_high)).astype(float)
    out["htf_sweep_prev_day_low"] = ((x.low < prev_day_low) & (x.close > prev_day_low)).astype(float)

    week_key = (day_key - pd.to_timedelta(x.index.day_of_week, unit="D"))
    weekly = x.groupby(week_key).agg(week_high=("high", "max"), week_low=("low", "min"))
    weekly["prev_high"] = weekly["week_high"].shift(1)
    weekly["prev_low"] = weekly["week_low"].shift(1)
    week_lookup = pd.Series(week_key, index=x.index)
    prev_week_high = pd.Series(week_lookup.map(weekly["prev_high"]).to_numpy(), index=x.index)
    prev_week_low = pd.Series(week_lookup.map(weekly["prev_low"]).to_numpy(), index=x.index)
    out["htf_prev_week_high_distance_atr"] = (prev_week_high - x.close) / atr
    out["htf_prev_week_low_distance_atr"] = (x.close - prev_week_low) / atr
    out["htf_prev_week_range_atr"] = (prev_week_high - prev_week_low) / atr
    out["htf_prev_week_levels_available"] = prev_week_high.notna().astype(float)
    # Zero plus an explicit availability flag is safer than leaking NaNs into
    # early short-history samples and keeps "level unavailable" distinct.
    for column in (
        "htf_prev_day_high_distance_atr", "htf_prev_day_low_distance_atr",
        "htf_prev_day_range_atr", "htf_prev_week_high_distance_atr",
        "htf_prev_week_low_distance_atr", "htf_prev_week_range_atr",
    ):
        out[column] = out[column].fillna(0.0)
    out["htf_sweep_prev_week_high"] = ((x.high > prev_week_high) & (x.close < prev_week_high)).astype(float)
    out["htf_sweep_prev_week_low"] = ((x.low < prev_week_low) & (x.close > prev_week_low)).astype(float)

    # DST-aware local session clocks. These are time-context features, not a
    # claim that all liquidity is visible in retail OHLC/tick-volume feeds.
    london = x.index.tz_convert("Europe/London")
    new_york = x.index.tz_convert("America/New_York")
    utc_minutes = x.index.hour * 60 + x.index.minute
    london_minutes = london.hour * 60 + london.minute
    ny_minutes = new_york.hour * 60 + new_york.minute
    out["session_asia"] = ((utc_minutes >= 0) & (utc_minutes < 8 * 60)).astype(float)
    out["session_london"] = ((london_minutes >= 7 * 60) & (london_minutes < 16 * 60)).astype(float)
    out["session_new_york"] = ((ny_minutes >= 8 * 60) & (ny_minutes < 17 * 60)).astype(float)
    out["session_london_new_york_overlap"] = ((out["session_london"] == 1) & (out["session_new_york"] == 1)).astype(float)
    out["session_london_open_first_hour"] = ((london_minutes >= 7 * 60) & (london_minutes < 8 * 60)).astype(float)
    out["session_new_york_open_first_hour"] = ((ny_minutes >= 8 * 60) & (ny_minutes < 9 * 60)).astype(float)
    out["session_london_fix_window"] = ((london_minutes >= 15 * 60 + 30) & (london_minutes < 16 * 60 + 30)).astype(float)
    return out.replace([np.inf, -np.inf], np.nan)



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
    ema200=x.close.ewm(span=200,adjust=False,min_periods=200).mean()
    up=ret.clip(lower=0).ewm(alpha=1/14,adjust=False).mean()
    dn=(-ret.clip(upper=0)).ewm(alpha=1/14,adjust=False).mean()
    rsi=100-100/(1+up/dn.replace(0,np.nan))
    vol=ret.rolling(32,min_periods=16).std()
    f=pd.DataFrame(index=x.index)
    for n in (1,2,4,8,16,32): f[f"ret{n}"]=x.close.pct_change(n)
    for n in (64,96,192): f[f"ret{n}"]=x.close.pct_change(n)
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
    f["ema_gap_55_200"]=(ema55-ema200)/atr
    f["ema_slope_55"]=ema55.diff(16)/atr
    rsi01=rsi/100
    f["rsi"]=rsi01
    f["rsi_slope_3"]=rsi01.diff(3)
    f["rsi_slope_6"]=rsi01.diff(6)
    f["rsi_cross_up_30"]=((rsi.shift(1)<30)&(rsi>=30)).astype(float)
    f["rsi_cross_down_70"]=((rsi.shift(1)>70)&(rsi<=70)).astype(float)
    f["rsi_above_50"]=(rsi>=50).astype(float)
    f["rsi_below_50"]=(rsi<50).astype(float)
    f["rsi_oversold"]=(rsi<=30).astype(float)
    f["rsi_overbought"]=(rsi>=70).astype(float)
    f["momentum"]=x.close.pct_change(8)/(vol*np.sqrt(8))
    # Directional movement / ADX, stochastic, Bollinger, Williams %R and channel location.
    up_move=x.high.diff()
    down_move=-x.low.diff()
    plus_dm=up_move.where((up_move>down_move)&(up_move>0),0.0)
    minus_dm=down_move.where((down_move>up_move)&(down_move>0),0.0)
    plus_di=100*plus_dm.ewm(alpha=1/14,adjust=False,min_periods=14).mean()/atr
    minus_di=100*minus_dm.ewm(alpha=1/14,adjust=False,min_periods=14).mean()/atr
    dx=100*(plus_di-minus_di).abs()/(plus_di+minus_di).replace(0,np.nan)
    f["adx_14"]=dx.ewm(alpha=1/14,adjust=False,min_periods=14).mean()/100
    f["plus_di_14"]=plus_di/100
    f["minus_di_14"]=minus_di/100
    low14=x.low.rolling(14,min_periods=14).min()
    high14=x.high.rolling(14,min_periods=14).max()
    stoch=100*(x.close-low14)/(high14-low14).replace(0,np.nan)
    f["stoch_k_14"]=stoch/100
    f["stoch_d_3"]=stoch.rolling(3,min_periods=3).mean()/100
    bb_mid=x.close.rolling(20,min_periods=20).mean()
    bb_std=x.close.rolling(20,min_periods=20).std()
    bb_upper=bb_mid+2*bb_std
    bb_lower=bb_mid-2*bb_std
    f["bb_percent_b"]=(x.close-bb_lower)/(bb_upper-bb_lower).replace(0,np.nan)
    f["bb_width"]=(bb_upper-bb_lower)/bb_mid.replace(0,np.nan)
    f["williams_r_14"]=-100*(high14-x.close)/(high14-low14).replace(0,np.nan)/100
    dc_low=x.low.rolling(20,min_periods=20).min()
    dc_high=x.high.rolling(20,min_periods=20).max()
    f["donchian_position_20"]=(x.close-dc_low)/(dc_high-dc_low).replace(0,np.nan)

    # Causal market regime and structure features. Rolling reference levels are
    # shifted one bar so the current candle cannot define its own breakout level.
    abs_path = x.close.diff().abs()
    path20 = abs_path.rolling(20, min_periods=20).sum().replace(0, np.nan)
    f["regime_trend_efficiency_20"] = (x.close - x.close.shift(20)).abs() / path20
    path96 = abs_path.rolling(96, min_periods=96).sum().replace(0, np.nan)
    f["regime_trend_efficiency_96"] = (x.close - x.close.shift(96)).abs() / path96
    f["regime_volatility_ratio_96"] = vol / vol.rolling(96, min_periods=48).median().replace(0, np.nan)
    vol_base = vol.rolling(96, min_periods=48).median().replace(0, np.nan)
    f["regime_volatility_ratio_20"] = vol / vol_base
    f["regime_directional_bias"] = np.sign(x.close - x.close.shift(20))
    f["regime_trend_strength"] = f["regime_trend_efficiency_20"] * f["adx_14"]
    f["regime_range_compression"] = (atr / atr.rolling(96, min_periods=48).median().replace(0, np.nan))
    prior_high20 = x.high.shift(1).rolling(20, min_periods=20).max()
    prior_low20 = x.low.shift(1).rolling(20, min_periods=20).min()
    prior_high50 = x.high.shift(1).rolling(50, min_periods=50).max()
    prior_low50 = x.low.shift(1).rolling(50, min_periods=50).min()
    prior_high96 = x.high.shift(1).rolling(96, min_periods=96).max()
    prior_low96 = x.low.shift(1).rolling(96, min_periods=96).min()
    f["structure_distance_prior_high_20_atr"] = (prior_high20 - x.close) / atr
    f["structure_distance_prior_low_20_atr"] = (x.close - prior_low20) / atr
    f["structure_distance_prior_high_50_atr"] = (prior_high50 - x.close) / atr
    f["structure_distance_prior_low_50_atr"] = (x.close - prior_low50) / atr
    f["structure_distance_prior_high_96_atr"] = (prior_high96 - x.close) / atr
    f["structure_distance_prior_low_96_atr"] = (x.close - prior_low96) / atr
    f["structure_break_up_20"] = (x.close > prior_high20).astype(float)
    f["structure_break_down_20"] = (x.close < prior_low20).astype(float)
    f["structure_break_up_50"] = (x.close > prior_high50).astype(float)
    f["structure_break_down_50"] = (x.close < prior_low50).astype(float)
    f["structure_break_up_96"] = (x.close > prior_high96).astype(float)
    f["structure_break_down_96"] = (x.close < prior_low96).astype(float)
    f["structure_sweep_high_20"] = ((x.high > prior_high20) & (x.close < prior_high20)).astype(float)
    f["structure_sweep_low_20"] = ((x.low < prior_low20) & (x.close > prior_low20)).astype(float)

    # Causal candlestick geometry and classic multi-candle patterns.
    candle_range=(x.high-x.low).replace(0,np.nan)
    body=(x.close-x.open).abs()
    upper=x.high-x[["open","close"]].max(axis=1)
    lower=x[["open","close"]].min(axis=1)-x.low
    bullish=x.close>x.open
    bearish=x.close<x.open
    prev_bull=bullish.shift(1).fillna(False)
    prev_bear=bearish.shift(1).fillna(False)
    prev_body=body.shift(1)
    prev_open=x.open.shift(1)
    prev_close=x.close.shift(1)
    body_ratio=body/candle_range
    upper_ratio=upper/candle_range
    lower_ratio=lower/candle_range
    small_body=body_ratio<=0.10
    long_body=body_ratio>=0.70
    f["candle_doji"]=small_body.astype(float)
    f["candle_dragonfly_doji"]=(small_body&(lower_ratio>=0.60)&(upper_ratio<=0.10)).astype(float)
    f["candle_gravestone_doji"]=(small_body&(upper_ratio>=0.60)&(lower_ratio<=0.10)).astype(float)
    f["candle_hammer_shape"]=((lower>=2*body)&(upper<=0.30*candle_range)&(body_ratio<=0.40)).astype(float)
    f["candle_inverted_hammer_shape"]=((upper>=2*body)&(lower<=0.30*candle_range)&(body_ratio<=0.40)).astype(float)
    f["candle_shooting_star_shape"]=f["candle_inverted_hammer_shape"]
    f["candle_hanging_man_shape"]=f["candle_hammer_shape"]
    # Same geometry can have different meaning depending on the preceding trend.
    down_context = (x.close.shift(1) < ema21.shift(1)) & (ema21.diff(4).shift(1) < 0)
    up_context = (x.close.shift(1) > ema21.shift(1)) & (ema21.diff(4).shift(1) > 0)
    f["candle_hammer_context"] = (f["candle_hammer_shape"].eq(1) & down_context).astype(float)
    f["candle_hanging_man_context"] = (f["candle_hammer_shape"].eq(1) & up_context).astype(float)
    f["candle_inverted_hammer_context"] = (f["candle_inverted_hammer_shape"].eq(1) & down_context).astype(float)
    f["candle_shooting_star_context"] = (f["candle_inverted_hammer_shape"].eq(1) & up_context).astype(float)
    f["candle_bullish_engulfing"]=(prev_bear&bullish&(x.open<=prev_close)&(x.close>=prev_open)&(body>prev_body)).astype(float)
    f["candle_bearish_engulfing"]=(prev_bull&bearish&(x.open>=prev_close)&(x.close<=prev_open)&(body>prev_body)).astype(float)
    f["candle_bullish_harami"]=(prev_bear&bullish&(x.open>=prev_close)&(x.close<=prev_open)&(body<prev_body)).astype(float)
    f["candle_bearish_harami"]=(prev_bull&bearish&(x.open<=prev_close)&(x.close>=prev_open)&(body<prev_body)).astype(float)
    prev_mid=(prev_open+prev_close)/2
    f["candle_piercing_line"]=(prev_bear&bullish&(x.open<prev_close)&(x.close>prev_mid)&(x.close<prev_open)).astype(float)
    f["candle_dark_cloud_cover"]=(prev_bull&bearish&(x.open>prev_close)&(x.close<prev_mid)&(x.close>prev_open)).astype(float)
    b2=bullish.shift(2).fillna(False); s2=bearish.shift(2).fillna(False)
    first_body=body.shift(2); first_mid=(x.open.shift(2)+x.close.shift(2))/2
    middle_small=(body.shift(1)/candle_range.shift(1))<=0.30
    f["candle_morning_star"]=(s2&middle_small&bullish&(x.close>first_mid)&(body>first_body*0.5)).astype(float)
    f["candle_evening_star"]=(b2&middle_small&bearish&(x.close<first_mid)&(body>first_body*0.5)).astype(float)
    f["candle_bullish_marubozu"]=(bullish&long_body&(upper_ratio<=0.10)&(lower_ratio<=0.10)).astype(float)
    f["candle_bearish_marubozu"]=(bearish&long_body&(upper_ratio<=0.10)&(lower_ratio<=0.10)).astype(float)
    f["candle_inside_bar"]=((x.high<x.high.shift(1))&(x.low>x.low.shift(1))).astype(float)
    f["candle_outside_bar"]=((x.high>x.high.shift(1))&(x.low<x.low.shift(1))).astype(float)
    b1=bullish.shift(1).fillna(False); b0=bullish.shift(2).fillna(False)
    s1=bearish.shift(1).fillna(False); s0=bearish.shift(2).fillna(False)
    f["candle_three_white_soldiers"]=(b0&b1&bullish&(x.close>x.close.shift(1))&(x.close.shift(1)>x.close.shift(2))).astype(float)
    f["candle_three_black_crows"]=(s0&s1&bearish&(x.close<x.close.shift(1))&(x.close.shift(1)<x.close.shift(2))).astype(float)
    tolerance=0.15*atr
    f["candle_tweezer_bottom"]=(prev_bear&bullish&((x.low-x.low.shift(1)).abs()<=tolerance)).astype(float)
    f["candle_tweezer_top"]=(prev_bull&bearish&((x.high-x.high.shift(1)).abs()<=tolerance)).astype(float)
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
    # Defragment after the large indicator block before adding time features.
    f = f.copy()
    hour=x.index.hour+x.index.minute/60
    f["hour_sin"],f["hour_cos"]=np.sin(2*np.pi*hour/24),np.cos(2*np.pi*hour/24)
    wd=x.index.day_of_week
    f["weekday_sin"],f["weekday_cos"]=np.sin(2*np.pi*wd/5),np.cos(2*np.pi*wd/5)
    micro=_m1_microstructure_features(x,execution_m1,atr)
    # Concatenate the aligned feature block once to avoid repeated DataFrame
    # column insertion and fragmentation during long historical retraining.
    edge = _advanced_edge_features(x, atr)
    f=pd.concat([f,micro,edge],axis=1)
    # A fixed, ordered M15 history window gives the temporal challenger access
    # to recent sequence shape. Positive shifts guarantee causal past-only input.
    temporal_columns = {
        f"{name}_lag{lag}": f[name].shift(lag)
        for lag in TEMPORAL_CONTEXT_LAGS
        for name in TEMPORAL_CONTEXT_BASE
    }
    f = pd.concat([f, pd.DataFrame(temporal_columns, index=f.index)], axis=1)
    return f.replace([np.inf,-np.inf],np.nan)

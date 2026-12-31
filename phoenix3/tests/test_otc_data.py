import pandas as pd
import numpy as np
from phoenix3.features import make_features, FEATURES
from phoenix3.engine import make_labels
from phoenix3.otc_data import _normalise_ohlc

def test_otc_ohlc_without_volume_is_supported():
    idx=pd.date_range("2026-01-01",periods=1800,freq="min",tz="UTC")
    close=1.1+np.cumsum(np.random.default_rng(5).normal(0,.0001,len(idx)))
    frame=pd.DataFrame({"timestamp":idx,"open":close,"high":close+.0001,
        "low":close-.0001,"close":close})
    data=_normalise_ohlc(frame)
    f=make_features(data)
    assert set(FEATURES).issubset(f.columns)
    assert (f["volume_available"]==0).all()
    assert f["macd_atr"].notna().sum()>1000

def test_labels_do_not_jump_across_missing_candles():
    idx=pd.to_datetime(["2026-01-01T00:00:00Z","2026-01-01T00:01:00Z",
                        "2026-01-01T00:04:00Z","2026-01-01T00:05:00Z"])
    close=pd.Series([1.0,1.1,1.2,1.3],index=idx)
    y=make_labels(close,1,0.0)
    assert y.iloc[0]==1
    assert pd.isna(y.iloc[1])
    assert y.iloc[2]==1

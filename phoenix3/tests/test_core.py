import numpy as np
import pandas as pd
from phoenix3.features import make_features, FEATURES
from phoenix3.engine import make_labels
from phoenix3.validation import purged_partitions, wilson

def sample(n=2200):
    rng=np.random.default_rng(7)
    idx=pd.date_range("2025-01-01",periods=n,freq="15min",tz="UTC")
    r=rng.normal(0,0.0004,n)
    close=1.1*np.exp(np.cumsum(r))
    op=np.r_[close[0],close[:-1]]
    wiggle=np.abs(rng.normal(0,0.0002,n))
    return pd.DataFrame({"open":op,"high":np.maximum(op,close)+wiggle,
       "low":np.minimum(op,close)-wiggle,"close":close,
       "volume":rng.integers(10,1000,n)},index=idx)

def test_features_are_finite_after_warmup():
    f=make_features(sample())
    assert set(FEATURES).issubset(f.columns)
    assert f.dropna().shape[0]>1000

def test_labels_use_future_close_and_neutral_class():
    c=pd.Series([1.0,1.1,.9,1.0])
    y=make_labels(c,1,0.01)
    assert y.iloc[0]==1
    assert y.iloc[1]==-1
    assert y.iloc[2]==0
    assert np.isnan(y.iloc[-1])

def test_purged_partitions_are_ordered_and_disjoint():
    p=purged_partitions(2000,8)
    assert p["train"][-1] < p["calibration"][0]
    assert p["calibration"][-1] < p["selection"][0]
    assert p["selection"][-1] < p["test"][0]

def test_wilson_interval():
    lo,hi=wilson(80,100)
    assert lo<.8<hi

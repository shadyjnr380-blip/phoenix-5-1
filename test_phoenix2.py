import numpy as np
import pandas as pd
from phoenix2.engine import make_direction_labels, _wilson
from phoenix2.model import Logistic, Platt
from phoenix2.features import FEATURES

def test_buy_sell_labels_are_independent():
    ix=pd.date_range("2026-01-01",periods=80,freq="15min",tz="UTC")
    close=np.full(80,1.1)
    f=pd.DataFrame({"open":close,"high":close+0.0001,"low":close-0.0001,
                    "close":close,"atr":np.full(80,0.0002)},index=ix)
    f.loc[ix[2],"high"]=1.101
    f.loc[ix[3],"low"]=1.099
    buy=make_direction_labels(f,1,horizon=8)
    sell=make_direction_labels(f,-1,horizon=8)
    assert buy.index.equals(sell.index)
    assert not buy.equals(1-sell)

def test_logistic_and_calibration():
    rng=np.random.default_rng(12)
    X=rng.normal(size=(500,len(FEATURES)))
    y=(X[:,0]+0.5*X[:,1]>0).astype(float)
    m=Logistic(epochs=300).fit(X[:350],y[:350])
    p=m.predict(X[350:])
    c=Platt().fit(p,y[350:])
    q=c.predict(p)
    assert np.isfinite(q).all()
    assert ((q>=0)&(q<=1)).all()

def test_wilson_interval_contains_observed_rate():
    lo,hi=_wilson(80,100)
    assert lo<0.8<hi

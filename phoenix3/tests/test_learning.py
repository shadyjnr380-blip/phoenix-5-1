import numpy as np
import pytest
from phoenix3.learning import LearningStore, population_stability_index, promotion_decision

def test_forecast_journal_and_resolution(tmp_path):
    s=LearningStore(tmp_path/"learn.sqlite")
    s.record_forecast(pair="EURUSD",feed_id="fx-test",candle_time="t1",expiry_time="2099-01-01",
      probabilities=[.1,.2,.7],signal="BUY",model_version="v1",features={"rsi":.6})
    with s.connect() as db:
        row=db.execute("SELECT id FROM forecasts").fetchone()
    assert s.resolve_forecast(row[0],1)
    assert not s.resolve_forecast(row[0],-1)
    m=s.recent_performance("EURUSD","v1")
    assert m["resolved"]==1 and m["accuracy"]==1

def test_invalid_probabilities_rejected(tmp_path):
    s=LearningStore(tmp_path/"learn.sqlite")
    with pytest.raises(ValueError):
      s.record_forecast(pair="EURUSD",feed_id="x",candle_time="t",expiry_time="e",
       probabilities=[.2,.2,.2],signal="WAIT",model_version="v1")

def test_drift_metric_and_promotion_gate():
    rng=np.random.default_rng(2)
    a=rng.normal(size=1000)
    b=rng.normal(1,size=1000)
    assert population_stability_index(a,b)>0.1
    champ={"signals":200,"expectancy_per_stake":.02,"brier_score":.24,"accuracy_wilson_95_pct":[.6,.7]}
    challenger={"signals":200,"expectancy_per_stake":.04,"brier_score":.22,"accuracy_wilson_95_pct":[.65,.75]}
    assert promotion_decision(champ,challenger)["promote"]

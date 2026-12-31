import numpy as np
import pytest
from phoenix3.learning import LearningStore, population_stability_index, promotion_decision

def test_forecast_journal_and_resolution(tmp_path):
    s=LearningStore(tmp_path/"learn.sqlite")
    s.record_forecast(pair="EURUSD",feed_id="fx-test",candle_time="2025-01-01T00:00:00Z",
      expiry_time="2025-01-01T00:16:00Z",probabilities=[.1,.2,.7],signal="BUY",
      model_version="v1",features={"rsi":.6})
    with s.connect() as db:
        row=db.execute("SELECT id FROM forecasts").fetchone()
    assert not s.resolve_forecast(row[0],1,verification_source="fx-test")
    assert s.resolve_forecast(row[0],1,verification_source="fx-test",
      entry_time="2025-01-01T00:01:00Z",expiry_time="2025-01-01T00:16:00Z",
      entry_price=1.1,exit_price=1.101)
    with pytest.raises(ValueError,match="does not match verified entry and exit prices"):
        s.resolve_forecast(row[0],-1,verification_source="tamper",
          entry_time="2025-01-01T00:01:00Z",expiry_time="2025-01-01T00:16:00Z",
          entry_price=1.1,exit_price=1.101)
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

def test_forecast_ledger_is_append_only_and_outcomes_are_events(tmp_path):
    s=LearningStore(tmp_path/"immutable.sqlite")
    forecast_id=s.record_forecast(
        pair="EURUSD",feed_id="test-feed",candle_time="2026-12-31T10:00:00Z",
        expiry_time="2026-12-31T10:16:00Z",probabilities=[.1,.1,.8],
        signal="BUY",model_version="v1",features={"rsi":55.0},
    )
    assert s.resolve_forecast(
        forecast_id,1,verification_source="test-feed",
        entry_time="2026-12-31T10:01:00Z",expiry_time="2026-12-31T10:16:00Z",
        entry_price=1.1,exit_price=1.101,
    )
    assert not s.resolve_forecast(forecast_id,-1,verification_source="tamper")
    with s.connect() as db:
        with pytest.raises(Exception,match="forecast records are immutable"):
            db.execute("UPDATE forecasts SET signal='SELL' WHERE id=?",(forecast_id,))
        with pytest.raises(Exception,match="append-only"):
            db.execute("UPDATE forecast_events SET outcome=-1 WHERE forecast_id=?",(forecast_id,))
        event=db.execute(
            "SELECT outcome,verification_source,details_json FROM forecast_events WHERE forecast_id=? AND event_type='OUTCOME_VERIFIED'",
            (forecast_id,),
        ).fetchone()
    assert event[0]==1 and event[1]=="test-feed"
    assert '"entry_price": 1.1' in event[2]
    assert s.recent_performance("EURUSD","v1")["accuracy"]==1


def test_pending_uses_timestamp_comparison_and_excludes_cancelled(tmp_path):
    from datetime import datetime, timedelta, timezone
    s=LearningStore(tmp_path/"pending.sqlite")
    now=datetime.now(timezone.utc)
    candle=now.replace(minute=(now.minute//15)*15,second=0,microsecond=0)-timedelta(hours=1)
    active=s.record_forecast(pair="EURUSD",feed_id="f",candle_time=candle.isoformat(),
        expiry_time=(candle+timedelta(minutes=16)).isoformat(),
        probabilities=[.1,.1,.8],signal="BUY",model_version="v1")
    cancelled_candle=candle+timedelta(minutes=15)
    cancelled=s.record_forecast(pair="EURUSD",feed_id="f",candle_time=cancelled_candle.isoformat(),
        expiry_time=(cancelled_candle+timedelta(minutes=16)).isoformat(),
        probabilities=[.8,.1,.1],signal="SELL",model_version="v1")
    assert s.cancel_forecast(cancelled,"entry conditions invalidated")
    pending=s.pending()
    assert [row[0] for row in pending]==[active]

def test_forecast_ledger_rejects_scope_schedule_and_conflicting_duplicates(tmp_path):
    s=LearningStore(tmp_path/"strict.sqlite")
    base=dict(pair="EURUSD",feed_id="feed",candle_time="2026-12-31T10:00:00Z",
        expiry_time="2026-12-31T10:16:00Z",probabilities=[.1,.1,.8],
        signal="BUY",model_version="v1",features={"rsi":55.0})
    forecast_id=s.record_forecast(**base)
    assert s.record_forecast(**base)==forecast_id
    conflict={**base,"probabilities":[.8,.1,.1],"signal":"SELL"}
    with pytest.raises(ValueError,match="Conflicting duplicate"):
        s.record_forecast(**conflict)
    gbp=s.record_forecast(**{**base,"pair":"GBPUSD","feed_id":"gbp-feed"})
    jpy=s.record_forecast(**{**base,"pair":"USDJPY","feed_id":"jpy-feed"})
    assert gbp != forecast_id and jpy != forecast_id
    with pytest.raises(ValueError,match="EURUSD, GBPUSD and USDJPY"):
        s.record_forecast(**{**base,"pair":"EURGBP"})
    with pytest.raises(ValueError,match="16 minutes"):
        s.record_forecast(**{**base,"expiry_time":"2026-12-31T10:15:00Z"})
    with pytest.raises(ValueError,match="highest-probability"):
        s.record_forecast(**{**base,"signal":"SELL"})

def test_forecast_state_cannot_be_both_cancelled_and_resolved(tmp_path):
    s=LearningStore(tmp_path/"state.sqlite")
    base=dict(pair="EURUSD",feed_id="f",candle_time="2026-12-31T10:00:00Z",
        expiry_time="2026-12-31T10:16:00Z",probabilities=[.1,.1,.8],
        signal="BUY",model_version="v1")
    cancelled=s.record_forecast(**base)
    assert s.cancel_forecast(cancelled,"scheduled entry invalidated")
    assert not s.resolve_forecast(cancelled,1,verification_source="f",
        entry_time="2026-12-31T10:01:00Z",expiry_time="2026-12-31T10:16:00Z",
        entry_price=1.1,exit_price=1.101)
    resolved=s.record_forecast(**{**base,"candle_time":"2026-12-31T10:15:00Z",
        "expiry_time":"2026-12-31T10:31:00Z"})
    assert s.resolve_forecast(resolved,1,verification_source="f",
        entry_time="2026-12-31T10:16:00Z",expiry_time="2026-12-31T10:31:00Z",
        entry_price=1.1,exit_price=1.101)
    assert not s.cancel_forecast(resolved,"late cancellation")

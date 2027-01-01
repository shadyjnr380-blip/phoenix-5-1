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
    champ={"signals":200,"expectancy_per_stake":.02,"brier_score":.24,"accuracy_pct_excluding_ties":62.0,"accuracy_wilson_95_pct":[.6,.7]}
    challenger={"signals":200,"expectancy_per_stake":.04,"brier_score":.22,"accuracy_pct_excluding_ties":64.0,"accuracy_wilson_95_pct":[.65,.75]}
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
    assert gbp != forecast_id
    with pytest.raises(ValueError,match="EURUSD and GBPUSD"):
        s.record_forecast(**{**base,"pair":"USDJPY"})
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


def test_recent_performance_excludes_ties_from_win_rate(tmp_path):
    from datetime import datetime, timedelta
    s=LearningStore(tmp_path/"ties.sqlite")
    forecasts=[
        ("2026-12-31T10:00:00Z",[.1,.1,.8],"BUY",1),
        ("2026-12-31T10:15:00Z",[.8,.1,.1],"SELL",-1),
        ("2026-12-31T10:30:00Z",[.1,.1,.8],"BUY",0),
        ("2026-12-31T10:45:00Z",[.1,.8,.1],"WAIT",0),
    ]
    for candle,probs,signal,outcome in forecasts:
        start_time=datetime.fromisoformat(candle.replace("Z","+00:00"))
        fid=s.record_forecast(pair="EURUSD",feed_id="f",candle_time=candle,
            expiry_time=(start_time+timedelta(minutes=16)).isoformat(),
            probabilities=probs,signal=signal,model_version="v1")
        s.resolve_forecast(fid,outcome,verification_source="f",
            entry_time=(start_time+timedelta(minutes=1)).isoformat(),
            expiry_time=(start_time+timedelta(minutes=16)).isoformat(),
            entry_price=1.1,exit_price=1.101 if outcome==1 else (1.099 if outcome==-1 else 1.1))
    metrics=s.recent_performance("EURUSD","v1")
    assert metrics["signals"]==3
    assert metrics["decisive_signals"]==2
    assert metrics["ties"]==1
    assert metrics["accuracy_pct_excluding_ties"]==100.0


def test_promotion_gate_rejects_under_60_percent(tmp_path):
    champion={"signals":200,"expectancy_per_stake":.01,"brier_score":.24,
        "accuracy_pct_excluding_ties":61.0,"accuracy_wilson_95_pct":[.56,.66]}
    challenger={"signals":200,"expectancy_per_stake":.03,"brier_score":.20,
        "accuracy_pct_excluding_ties":59.9,"accuracy_wilson_95_pct":[.55,.65]}
    decision=promotion_decision(champion,challenger)
    assert not decision["promote"]
    assert "below 60%" in decision["reason"]

def test_adaptive_weight_proposal_uses_only_verified_member_snapshots(tmp_path):
    store = LearningStore(tmp_path / "adaptive.sqlite")
    from datetime import datetime, timedelta, timezone
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    for i, outcome in enumerate([1, -1, 1, -1]):
        candle = start + timedelta(minutes=15*i)
        good = [0.05, 0.05, 0.90] if outcome == 1 else [0.90, 0.05, 0.05]
        bad = [0.90, 0.05, 0.05] if outcome == 1 else [0.05, 0.05, 0.90]
        fid = store.record_forecast(
            pair="EURUSD", feed_id="feed", candle_time=candle.isoformat(),
            expiry_time=(candle + timedelta(minutes=16)).isoformat(),
            probabilities=[0.1, 0.1, 0.8], signal="BUY", model_version="v1",
            features={"ensemble_member_probabilities":{"good":good,"bad":bad}},
        )
        assert store.resolve_forecast(
            fid, outcome, verification_source="feed",
            entry_time=(candle + timedelta(minutes=1)).isoformat(),
            expiry_time=(candle + timedelta(minutes=16)).isoformat(),
            entry_price=1.1, exit_price=1.101 if outcome == 1 else 1.099,
        )
    proposal = store.adaptive_weight_proposal("EURUSD", min_outcomes=4)
    assert proposal["adapted"]
    assert proposal["verified_forecasts_used"] == 4
    assert proposal["weights"]["good"] > proposal["weights"]["bad"]
    assert store.record_adaptive_proposal(proposal)
    assert not store.record_adaptive_proposal(proposal)
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM adaptive_weight_proposals").fetchone()[0] == 1


def test_condition_performance_groups_only_verified_outcomes(tmp_path):
    from datetime import datetime, timedelta, timezone
    store = LearningStore(tmp_path / "conditions.sqlite")
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    cases = [
        ("BUY", 1, "trending_normal", 0.70),
        ("BUY", -1, "trending_normal", 0.70),
        ("SELL", -1, "ranging_quiet", 0.60),
        ("SELL", 0, "ranging_quiet", 0.60),
    ]
    for i, (side, outcome, regime, confidence) in enumerate(cases):
        candle = start + timedelta(minutes=15*i)
        probs = [0.1, 0.1, 0.8] if side == "BUY" else [0.8, 0.1, 0.1]
        fid = store.record_forecast(
            pair="EURUSD", feed_id="feed", candle_time=candle.isoformat(),
            expiry_time=(candle + timedelta(minutes=16)).isoformat(),
            probabilities=probs, signal=side, model_version="v1",
            features={"market_regime": regime, "directional_confidence": confidence},
        )
        assert store.resolve_forecast(
            fid, outcome, verification_source="feed",
            entry_time=(candle + timedelta(minutes=1)).isoformat(),
            expiry_time=(candle + timedelta(minutes=16)).isoformat(),
            entry_price=1.1,
            exit_price=1.101 if outcome == 1 else (1.099 if outcome == -1 else 1.1),
        )
    report = store.condition_performance("EURUSD", "v1", min_decisive=1)
    assert report["verified_outcomes_only"] is True
    assert report["verified_forecasts"] == 4
    trend = next(row for row in report["conditions"] if row["regime"] == "trending_normal")
    assert trend["signals"] == 2
    assert trend["wins"] == 1 and trend["losses"] == 1
    assert trend["win_rate_pct_excluding_ties"] == 50.0
    assert trend["evidence"] == "SUFFICIENT"
    ranging = next(row for row in report["conditions"] if row["regime"] == "ranging_quiet")
    assert ranging["ties"] == 1

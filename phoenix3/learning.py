"""Safe continual-learning utilities for PHOENIX 3.

This module stores forecasts and later outcomes. It does not self-modify a
production model. Retraining and promotion remain separate, audited steps.
"""
from __future__ import annotations
import json, sqlite3, time
from pathlib import Path
import numpy as np

SCHEMA = """
CREATE TABLE IF NOT EXISTS forecasts (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 created_at REAL NOT NULL,
 pair TEXT NOT NULL,
 feed_id TEXT NOT NULL,
 candle_time TEXT NOT NULL,
 expiry_time TEXT NOT NULL,
 p_sell REAL NOT NULL,
 p_wait REAL NOT NULL,
 p_buy REAL NOT NULL,
 signal TEXT NOT NULL,
 model_version TEXT NOT NULL,
 feature_json TEXT,
 outcome INTEGER,
 resolved_at REAL,
 UNIQUE(pair,feed_id,candle_time,model_version)
);
CREATE INDEX IF NOT EXISTS idx_forecasts_pending ON forecasts(outcome,expiry_time);
CREATE TABLE IF NOT EXISTS forecast_events (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 forecast_id INTEGER NOT NULL REFERENCES forecasts(id),
 event_type TEXT NOT NULL CHECK(event_type IN ('SIGNAL_RECORDED','SIGNAL_CANCELLED','OUTCOME_VERIFIED')),
 occurred_at REAL NOT NULL,
 outcome INTEGER CHECK(outcome IN (-1,0,1)),
 verification_source TEXT,
 details_json TEXT,
 UNIQUE(forecast_id,event_type)
);
CREATE INDEX IF NOT EXISTS idx_forecast_events_type ON forecast_events(forecast_id,event_type);
CREATE TRIGGER IF NOT EXISTS forecasts_immutable_update
BEFORE UPDATE ON forecasts BEGIN
 SELECT RAISE(ABORT,'forecast records are immutable');
END;
CREATE TRIGGER IF NOT EXISTS forecasts_immutable_delete
BEFORE DELETE ON forecasts BEGIN
 SELECT RAISE(ABORT,'forecast records are immutable');
END;
CREATE TRIGGER IF NOT EXISTS forecast_events_immutable_update
BEFORE UPDATE ON forecast_events BEGIN
 SELECT RAISE(ABORT,'forecast events are append-only');
END;
CREATE TRIGGER IF NOT EXISTS forecast_events_immutable_delete
BEFORE DELETE ON forecast_events BEGIN
 SELECT RAISE(ABORT,'forecast events are append-only');
END;
CREATE TABLE IF NOT EXISTS model_registry (
 model_version TEXT PRIMARY KEY,
 created_at REAL NOT NULL,
 parent_version TEXT,
 validation_json TEXT NOT NULL,
 status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS market_health (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 checked_at REAL NOT NULL,
 pair TEXT NOT NULL,
 feed_id TEXT NOT NULL,
 status TEXT NOT NULL,
 details_json TEXT NOT NULL
);
"""

class LearningStore:
    def __init__(self, path="phoenix_learning.sqlite3"):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as db: db.executescript(SCHEMA)

    def connect(self):
        db=sqlite3.connect(self.path,timeout=30)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def record_forecast(self, *, pair, feed_id, candle_time, expiry_time,
                        probabilities, signal, model_version, features=None):
        p=np.asarray(probabilities,dtype=float)
        if p.shape!=(3,) or not np.isfinite(p).all() or (p<0).any() or not np.isclose(p.sum(),1,atol=1e-5):
            raise ValueError("Probabilities must be three finite values summing to one")
        if signal not in {"BUY","SELL","WAIT"}: raise ValueError("Invalid signal")
        if not all(isinstance(v,str) and v.strip() for v in (pair,feed_id,candle_time,expiry_time,model_version)):
            raise ValueError("Forecast identity and timestamps must be non-empty strings")
        with self.connect() as db:
            db.execute("""INSERT OR IGNORE INTO forecasts
            (created_at,pair,feed_id,candle_time,expiry_time,p_sell,p_wait,p_buy,
             signal,model_version,feature_json)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (time.time(),pair,feed_id,candle_time,expiry_time,*map(float,p),
             signal,model_version,json.dumps(features,allow_nan=False) if features is not None else None))
            row=db.execute("""SELECT id FROM forecasts
                WHERE pair=? AND feed_id=? AND candle_time=? AND model_version=?""",
                (pair,feed_id,candle_time,model_version)).fetchone()
            forecast_id=int(row[0])
            db.execute("""INSERT OR IGNORE INTO forecast_events
                (forecast_id,event_type,occurred_at,details_json)
                VALUES(?,'SIGNAL_RECORDED',?,?)""",
                (forecast_id,time.time(),json.dumps({"signal":signal},allow_nan=False)))
            return forecast_id

    def resolve_forecast(self, forecast_id, outcome, *, verification_source="UNSPECIFIED",
                         entry_time=None, expiry_time=None, entry_price=None, exit_price=None):
        if outcome not in {-1,0,1}: raise ValueError("Outcome must be -1, 0, or 1")
        for name, price in (("entry_price",entry_price),("exit_price",exit_price)):
            if price is not None and (not np.isfinite(float(price)) or float(price)<=0):
                raise ValueError(f"{name} must be finite and positive")
        details={"entry_time":entry_time,"expiry_time":expiry_time,
                 "entry_price":entry_price,"exit_price":exit_price}
        with self.connect() as db:
            cur=db.execute("""INSERT OR IGNORE INTO forecast_events
                (forecast_id,event_type,occurred_at,outcome,verification_source,details_json)
                VALUES(?,'OUTCOME_VERIFIED',?,?,?,?)""",
                (int(forecast_id),time.time(),int(outcome),str(verification_source),
                 json.dumps(details,allow_nan=False)))
            return cur.rowcount==1

    def cancel_forecast(self, forecast_id, reason):
        if not isinstance(reason,str) or not reason.strip():
            raise ValueError("Cancellation reason must be non-empty")
        with self.connect() as db:
            cur=db.execute("""INSERT OR IGNORE INTO forecast_events
                (forecast_id,event_type,occurred_at,details_json)
                VALUES(?,'SIGNAL_CANCELLED',?,?)""",
                (int(forecast_id),time.time(),json.dumps({"reason":reason},allow_nan=False)))
            return cur.rowcount==1

    def pending(self, limit=1000):
        if int(limit)<1: raise ValueError("limit must be positive")
        with self.connect() as db:
            return db.execute("""SELECT f.id,f.pair,f.feed_id,f.candle_time,f.expiry_time
                FROM forecasts f
                WHERE f.signal IN ('BUY','SELL')
                  AND CAST(strftime('%s',f.expiry_time) AS REAL)<=?
                  AND COALESCE(f.outcome,
                    (SELECT e.outcome FROM forecast_events e
                     WHERE e.forecast_id=f.id AND e.event_type='OUTCOME_VERIFIED')) IS NULL
                  AND NOT EXISTS (SELECT 1 FROM forecast_events c
                     WHERE c.forecast_id=f.id AND c.event_type='SIGNAL_CANCELLED')
                ORDER BY CAST(strftime('%s',f.expiry_time) AS REAL) LIMIT ?""",
                (time.time(),int(limit))).fetchall()

    def recent_performance(self, pair, model_version, limit=500):
        with self.connect() as db:
            rows=db.execute("""SELECT f.signal,COALESCE(e.outcome,f.outcome),f.p_sell,f.p_wait,f.p_buy
                FROM forecasts f
                LEFT JOIN forecast_events e
                  ON e.forecast_id=f.id AND e.event_type='OUTCOME_VERIFIED'
                WHERE f.pair=? AND f.model_version=?
                  AND COALESCE(e.outcome,f.outcome) IS NOT NULL
                ORDER BY COALESCE(e.occurred_at,f.resolved_at) DESC LIMIT ?""",
                (pair,model_version,int(limit))).fetchall()
        if not rows: return {"resolved":0,"accuracy":None,"brier":None}
        active=[r for r in rows if r[0]!="WAIT"]
        wins=sum((r[0]=="BUY" and r[1]==1) or (r[0]=="SELL" and r[1]==-1) for r in active)
        brier=np.mean([((r[2]-(r[1]==-1))**2+(r[3]-(r[1]==0))**2+(r[4]-(r[1]==1))**2)/3 for r in rows])
        return {"resolved":len(rows),"signals":len(active),
                "accuracy":wins/len(active) if active else None,"brier":float(brier)}

    def register_model(self, version, validation, parent=None, status="candidate"):
        if status not in {"candidate","champion","rejected","archived"}: raise ValueError("Invalid status")
        with self.connect() as db:
            db.execute("INSERT INTO model_registry VALUES(?,?,?,?,?)",
                       (version,time.time(),parent,json.dumps(validation,allow_nan=False),status))

def population_stability_index(reference, current, bins=10):
    """PSI for drift alerts; requires finite numeric samples."""
    a=np.asarray(reference,float); b=np.asarray(current,float)
    a=a[np.isfinite(a)]; b=b[np.isfinite(b)]
    if len(a)<100 or len(b)<100: return None
    edges=np.unique(np.quantile(a,np.linspace(0,1,bins+1)))
    if len(edges)<3: return 0.0
    edges[0],edges[-1]=-np.inf,np.inf
    pa=np.histogram(a,bins=edges)[0]/len(a)
    pb=np.histogram(b,bins=edges)[0]/len(b)
    pa=np.clip(pa,1e-6,None); pb=np.clip(pb,1e-6,None)
    return float(np.sum((pb-pa)*np.log(pb/pa)))

def promotion_decision(champion, challenger, min_signals=100):
    """Conservative gate: candidate must beat champion on untouched evidence."""
    required={"signals","expectancy_per_stake","brier_score","accuracy_wilson_95_pct"}
    if not required.issubset(champion) or not required.issubset(challenger):
        return {"promote":False,"reason":"Missing evaluation evidence"}
    if challenger["signals"]<min_signals:
        return {"promote":False,"reason":"Insufficient out-of-sample signals"}
    if challenger["expectancy_per_stake"]<=champion["expectancy_per_stake"]:
        return {"promote":False,"reason":"No improvement in payout-adjusted expectancy"}
    if challenger["brier_score"]>=champion["brier_score"]:
        return {"promote":False,"reason":"Probability calibration did not improve"}
    if challenger["accuracy_wilson_95_pct"][0] <= champion["accuracy_wilson_95_pct"][0]:
        return {"promote":False,"reason":"Lower confidence bound did not improve"}
    return {"promote":True,"reason":"All promotion gates passed; human approval still required"}

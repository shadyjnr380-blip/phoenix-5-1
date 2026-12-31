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
        with self.connect() as db:
            db.execute("""INSERT OR IGNORE INTO forecasts
            (created_at,pair,feed_id,candle_time,expiry_time,p_sell,p_wait,p_buy,
             signal,model_version,feature_json)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (time.time(),pair,feed_id,candle_time,expiry_time,*map(float,p),
             signal,model_version,json.dumps(features,allow_nan=False) if features is not None else None))

    def resolve_forecast(self, forecast_id, outcome):
        if outcome not in {-1,0,1}: raise ValueError("Outcome must be -1, 0, or 1")
        with self.connect() as db:
            cur=db.execute("UPDATE forecasts SET outcome=?,resolved_at=? WHERE id=? AND outcome IS NULL",
                           (outcome,time.time(),forecast_id))
            return cur.rowcount==1

    def pending(self, limit=1000):
        with self.connect() as db:
            return db.execute("""SELECT id,pair,feed_id,candle_time,expiry_time
                FROM forecasts WHERE outcome IS NULL AND expiry_time<=?
                ORDER BY expiry_time LIMIT ?""",(time.time(),int(limit))).fetchall()

    def recent_performance(self, pair, model_version, limit=500):
        with self.connect() as db:
            rows=db.execute("""SELECT signal,outcome,p_sell,p_wait,p_buy
                FROM forecasts WHERE pair=? AND model_version=? AND outcome IS NOT NULL
                ORDER BY resolved_at DESC LIMIT ?""",(pair,model_version,int(limit))).fetchall()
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

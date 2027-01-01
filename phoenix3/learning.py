"""Safe continual-learning utilities for PHOENIX 3.

This module stores forecasts and later outcomes. It does not self-modify a
production model. Retraining and promotion remain separate, audited steps.
"""
from __future__ import annotations
import json, sqlite3, time
from pathlib import Path
import numpy as np
from .intelligence import adaptive_member_weights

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
CREATE TABLE IF NOT EXISTS adaptive_weight_proposals (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 pair TEXT NOT NULL,
 created_at REAL NOT NULL,
 latest_outcome_at REAL NOT NULL,
 sample_size INTEGER NOT NULL,
 member_set_json TEXT NOT NULL,
 proposal_json TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'PROPOSED_NOT_APPLIED',
 UNIQUE(pair,latest_outcome_at,member_set_json)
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
        if pair not in {"EURUSD", "GBPUSD"}:
            raise ValueError("PHOENIX ledger accepts EURUSD and GBPUSD only")
        if signal not in {"BUY","SELL","WAIT"}:
            raise ValueError("Invalid signal")
        expected_signal=("SELL","WAIT","BUY")[int(np.argmax(p))]
        if signal != expected_signal:
            raise ValueError("Signal must match the highest-probability class")
        if not all(isinstance(v,str) and v.strip() for v in (feed_id,model_version)):
            raise ValueError("Feed identity and model version must be non-empty")
        from datetime import datetime, timedelta, timezone
        def parse_utc(value, name):
            if not isinstance(value,str) or not value.strip():
                raise ValueError(f"{name} must be an ISO-8601 timestamp")
            try:
                parsed=datetime.fromisoformat(value.replace("Z","+00:00"))
            except ValueError as exc:
                raise ValueError(f"{name} must be an ISO-8601 timestamp") from exc
            if parsed.tzinfo is None:
                raise ValueError(f"{name} must include a timezone")
            return parsed.astimezone(timezone.utc)
        candle=parse_utc(candle_time,"candle_time")
        expiry=parse_utc(expiry_time,"expiry_time")
        if candle.second or candle.microsecond or candle.minute % 15:
            raise ValueError("Signal candle close must align to an exact M15 boundary")
        if expiry != candle + timedelta(minutes=16):
            raise ValueError("Forecast expiry must be exactly 16 minutes after M15 signal close")
        if features is not None and not isinstance(features,dict):
            raise ValueError("features must be a JSON object")
        feature_json=json.dumps(features,allow_nan=False,sort_keys=True) if features is not None else None
        candle_text=candle.isoformat()
        expiry_text=expiry.isoformat()
        with self.connect() as db:
            db.execute("""INSERT OR IGNORE INTO forecasts
            (created_at,pair,feed_id,candle_time,expiry_time,p_sell,p_wait,p_buy,
             signal,model_version,feature_json)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (time.time(),pair,feed_id,candle_text,expiry_text,*map(float,p),
             signal,model_version,feature_json))
            row=db.execute("""SELECT id,p_sell,p_wait,p_buy,signal,expiry_time,feature_json
                FROM forecasts WHERE pair=? AND feed_id=? AND candle_time=? AND model_version=?""",
                (pair,feed_id,candle_text,model_version)).fetchone()
            if row is None:
                raise RuntimeError("Forecast insert failed without a retrievable ledger record")
            forecast_id=int(row[0])
            recorded=np.asarray(row[1:4],dtype=float)
            if (not np.allclose(recorded,p,rtol=0,atol=1e-12) or row[4]!=signal
                    or row[5]!=expiry_text or row[6]!=feature_json):
                raise ValueError("Conflicting duplicate forecast; immutable ledger record preserved")
            db.execute("""INSERT OR IGNORE INTO forecast_events
                (forecast_id,event_type,occurred_at,details_json)
                VALUES(?,'SIGNAL_RECORDED',?,?)""",
                (forecast_id,time.time(),json.dumps({"signal":signal},allow_nan=False)))
            return forecast_id

    def resolve_forecast(self, forecast_id, outcome, *, verification_source="UNSPECIFIED",
                         entry_time=None, expiry_time=None, entry_price=None, exit_price=None):
        """Append an outcome only when its scheduled execution can be verified.

        A forecast is formed at a completed M15 candle. PHOENIX enters 60
        seconds later and settles 15 minutes after entry. Missing execution
        evidence is not a loss, win, or verified outcome: it remains pending.
        """
        if outcome not in {-1,0,1}: raise ValueError("Outcome must be -1, 0, or 1")
        if not isinstance(verification_source,str) or not verification_source.strip() or verification_source.strip().upper()=="UNSPECIFIED":
            return False
        if any(v is None for v in (entry_time,expiry_time,entry_price,exit_price)):
            return False
        for name, price in (("entry_price",entry_price),("exit_price",exit_price)):
            if not np.isfinite(float(price)) or float(price)<=0:
                raise ValueError(f"{name} must be finite and positive")
        from datetime import datetime, timedelta
        def parse_utc(value, name):
            if not isinstance(value,str) or not value.strip():
                raise ValueError(f"{name} must be an ISO-8601 timestamp")
            try:
                parsed=datetime.fromisoformat(value.replace("Z","+00:00"))
            except ValueError as exc:
                raise ValueError(f"{name} must be an ISO-8601 timestamp") from exc
            if parsed.tzinfo is None:
                raise ValueError(f"{name} must include a timezone")
            return parsed.astimezone(__import__("datetime").timezone.utc)
        entry=parse_utc(entry_time,"entry_time")
        expiry=parse_utc(expiry_time,"expiry_time")
        entry_price=float(entry_price); exit_price=float(exit_price)
        price_outcome=1 if exit_price>entry_price else (-1 if exit_price<entry_price else 0)
        if int(outcome)!=price_outcome:
            raise ValueError("Outcome does not match verified entry and exit prices")
        with self.connect() as db:
            forecast=db.execute(
                "SELECT candle_time,expiry_time FROM forecasts WHERE id=?",
                (int(forecast_id),),
            ).fetchone()
            if forecast is None:
                raise ValueError("Unknown forecast_id")
            state=db.execute(
                "SELECT event_type FROM forecast_events WHERE forecast_id=? AND event_type IN ('SIGNAL_CANCELLED','OUTCOME_VERIFIED')",
                (int(forecast_id),),
            ).fetchall()
            if state:
                return False
            candle=parse_utc(forecast[0],"candle_time")
            recorded_expiry=parse_utc(forecast[1],"forecast expiry_time")
            if entry != candle + timedelta(seconds=60):
                raise ValueError("Entry timestamp must be exactly 60 seconds after signal candle close")
            if expiry != entry + timedelta(minutes=15) or expiry != recorded_expiry:
                raise ValueError("Expiry timestamp must be exactly 15 minutes after scheduled entry and match forecast")
            details={"entry_time":entry.isoformat(),"expiry_time":expiry.isoformat(),
                     "entry_price":entry_price,"exit_price":exit_price}
            cur=db.execute("""INSERT OR IGNORE INTO forecast_events
                (forecast_id,event_type,occurred_at,outcome,verification_source,details_json)
                VALUES(?,'OUTCOME_VERIFIED',?,?,?,?)""",
                (int(forecast_id),time.time(),int(outcome),verification_source.strip(),
                 json.dumps(details,allow_nan=False)))
            return cur.rowcount==1

    def cancel_forecast(self, forecast_id, reason):
        if not isinstance(reason,str) or not reason.strip():
            raise ValueError("Cancellation reason must be non-empty")
        with self.connect() as db:
            exists=db.execute("SELECT 1 FROM forecasts WHERE id=?",(int(forecast_id),)).fetchone()
            if exists is None:
                raise ValueError("Unknown forecast_id")
            state=db.execute(
                "SELECT event_type FROM forecast_events WHERE forecast_id=? AND event_type IN ('SIGNAL_CANCELLED','OUTCOME_VERIFIED')",
                (int(forecast_id),),
            ).fetchone()
            if state:
                return False
            cur=db.execute("""INSERT INTO forecast_events
                (forecast_id,event_type,occurred_at,details_json)
                VALUES(?,'SIGNAL_CANCELLED',?,?)""",
                (int(forecast_id),time.time(),json.dumps({"reason":reason},allow_nan=False)))
            return cur.rowcount==1

    def pending(self, limit=1000):
        if int(limit)<1: raise ValueError("limit must be positive")
        with self.connect() as db:
            return db.execute("""SELECT f.id,f.pair,f.feed_id,f.candle_time,f.expiry_time
                FROM forecasts f
                WHERE CAST(strftime('%s',f.expiry_time) AS REAL)<=?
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
        decisive=[r for r in active if r[1] in (-1,1)]
        wins=sum((r[0]=="BUY" and r[1]==1) or (r[0]=="SELL" and r[1]==-1) for r in decisive)
        ties=sum(r[1]==0 for r in active)
        brier=np.mean([((r[2]-(r[1]==-1))**2+(r[3]-(r[1]==0))**2+(r[4]-(r[1]==1))**2)/3 for r in rows])
        accuracy=wins/len(decisive) if decisive else None
        return {"resolved":len(rows),"signals":len(active),
                "decisive_signals":len(decisive),"ties":ties,"wins":wins,
                "accuracy":accuracy,
                "accuracy_pct_excluding_ties":accuracy*100 if accuracy is not None else None,
                "brier":float(brier)}


    def condition_performance(self, pair, model_version, *, limit=1000, min_decisive=30):
        """Summarize verified outcomes by market regime, side and confidence band."""
        if pair not in {"EURUSD", "GBPUSD"}:
            raise ValueError("Unsupported pair")
        if not isinstance(model_version, str) or not model_version.strip():
            raise ValueError("model_version must be non-empty")
        if int(limit) < 1 or int(min_decisive) < 1:
            raise ValueError("limit and min_decisive must be positive")
        with self.connect() as db:
            rows = db.execute("""SELECT f.signal, f.feature_json, e.outcome
                FROM forecasts f JOIN forecast_events e
                  ON e.forecast_id=f.id AND e.event_type='OUTCOME_VERIFIED'
                WHERE f.pair=? AND f.model_version=?
                ORDER BY e.occurred_at DESC LIMIT ?""",
                (pair, model_version, int(limit))).fetchall()
        groups = {}
        for signal, feature_json, outcome in rows:
            if signal not in {"BUY", "SELL"} or outcome not in (-1, 0, 1):
                continue
            try:
                features = json.loads(feature_json) if feature_json else {}
            except (TypeError, ValueError, json.JSONDecodeError):
                features = {}
            regime = str(features.get("market_regime") or "UNKNOWN")
            try:
                confidence = float(features.get("directional_confidence"))
            except (TypeError, ValueError):
                confidence = float("nan")
            if not np.isfinite(confidence):
                band = "UNKNOWN"
            elif confidence < 0.55:
                band = "LOW"
            elif confidence < 0.65:
                band = "MEDIUM"
            else:
                band = "HIGH"
            key = (regime, signal, band)
            bucket = groups.setdefault(key, {"wins": 0, "losses": 0, "ties": 0})
            if outcome == 0:
                bucket["ties"] += 1
            elif (signal == "BUY" and outcome == 1) or (signal == "SELL" and outcome == -1):
                bucket["wins"] += 1
            else:
                bucket["losses"] += 1

        summaries = []
        for (regime, side, band), values in sorted(groups.items()):
            wins, losses, ties = values["wins"], values["losses"], values["ties"]
            decisive = wins + losses
            total = decisive + ties
            rate = wins / decisive if decisive else None
            if decisive:
                z = 1.96
                denom = 1 + z*z/decisive
                center = rate + z*z/(2*decisive)
                margin = z*np.sqrt((rate*(1-rate)+z*z/(4*decisive))/decisive)
                lower = max(0.0, (center-margin)/denom)
                upper = min(1.0, (center+margin)/denom)
            else:
                lower = upper = None
            summaries.append({
                "regime": regime, "side": side, "confidence_band": band,
                "signals": int(total), "decisive_signals": int(decisive),
                "wins": int(wins), "losses": int(losses), "ties": int(ties),
                "win_rate_pct_excluding_ties": 100*rate if rate is not None else None,
                "wilson_95_pct_excluding_ties": [100*lower, 100*upper]
                    if lower is not None else None,
                "evidence": "SUFFICIENT" if decisive >= int(min_decisive) else "INSUFFICIENT",
            })
        summaries.sort(key=lambda row: (row["decisive_signals"], row["regime"], row["side"]), reverse=True)
        return {
            "pair": pair, "model_version": model_version,
            "verified_forecasts": len(rows), "conditions": summaries,
            "minimum_decisive_for_sufficient_evidence": int(min_decisive),
            "verified_outcomes_only": True,
        }

    def adaptive_weight_proposal(self, pair, *, min_outcomes=100, limit=1000):
        """Propose ensemble weights from matured verified forecasts with member snapshots.

        Only OUTCOME_VERIFIED events are eligible. The proposal is diagnostic and
        must be evaluated on a separate locked test before any model change.
        """
        if pair not in {"EURUSD", "GBPUSD"}:
            raise ValueError("Unsupported pair")
        with self.connect() as db:
            rows = db.execute("""SELECT f.feature_json,e.outcome,e.occurred_at
                FROM forecasts f JOIN forecast_events e
                  ON e.forecast_id=f.id AND e.event_type='OUTCOME_VERIFIED'
                WHERE f.pair=? AND f.feature_json IS NOT NULL
                ORDER BY e.occurred_at DESC LIMIT ?""", (pair, int(limit))).fetchall()
        snapshots = []
        outcomes = []
        outcome_times = []
        for feature_json, outcome, occurred_at in rows:
            try:
                features = json.loads(feature_json)
                members = features.get("ensemble_member_probabilities", {})
                if not isinstance(members, dict) or not members:
                    continue
                snapshots.append(members)
                outcomes.append(int(outcome))
                outcome_times.append(float(occurred_at))
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
        if not snapshots:
            return {"weights": {}, "sample_size": 0, "adapted": False,
                    "reason": "No verified forecasts contain member probability snapshots"}
        # Use only a stable common member set; do not impute missing model votes.
        common = set(snapshots[0])
        for snapshot in snapshots[1:]:
            common.intersection_update(snapshot)
        if not common:
            return {"weights": {}, "sample_size": 0, "adapted": False,
                    "reason": "No common model members across verified forecasts"}
        names = sorted(common)
        matrices = {name: np.asarray([row[name] for row in snapshots], dtype=float)
                    for name in names}
        proposal = adaptive_member_weights(matrices, outcomes, min_outcomes=min_outcomes)
        proposal["pair"] = pair
        proposal["verified_forecasts_used"] = len(outcomes)
        proposal["member_set"] = names
        proposal["latest_outcome_at"] = max(outcome_times)
        return proposal

    def record_adaptive_proposal(self, proposal):
        """Persist a deduplicated, immutable proposal; never apply it to active weights."""
        if not isinstance(proposal, dict) or not proposal.get("adapted"):
            return False
        pair = proposal.get("pair")
        weights = proposal.get("weights")
        members = proposal.get("member_set")
        sample_size = proposal.get("verified_forecasts_used")
        latest = proposal.get("latest_outcome_at")
        if pair not in {"EURUSD", "GBPUSD"} or not isinstance(weights, dict) or not weights:
            raise ValueError("Adaptive proposal identity or weights are invalid")
        if not isinstance(members, list) or sorted(weights) != sorted(members):
            raise ValueError("Adaptive proposal member set does not match its weights")
        if not isinstance(sample_size, int) or sample_size < 1 or not np.isfinite(float(latest)):
            raise ValueError("Adaptive proposal sample metadata is invalid")
        values = np.asarray(list(weights.values()), dtype=float)
        if not np.isfinite(values).all() or (values < 0).any() or not np.isclose(values.sum(), 1, atol=1e-8):
            raise ValueError("Adaptive proposal weights must be finite and sum to one")
        member_json = json.dumps(sorted(members), separators=(",", ":"))
        proposal_json = json.dumps(proposal, sort_keys=True, allow_nan=False)
        with self.connect() as db:
            cursor = db.execute("""INSERT OR IGNORE INTO adaptive_weight_proposals
                (pair,created_at,latest_outcome_at,sample_size,member_set_json,proposal_json)
                VALUES(?,?,?,?,?,?)""",
                (pair, time.time(), float(latest), sample_size, member_json, proposal_json))
            return cursor.rowcount == 1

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
    required={"signals","expectancy_per_stake","brier_score","accuracy_wilson_95_pct","accuracy_pct_excluding_ties"}
    if not required.issubset(champion) or not required.issubset(challenger):
        return {"promote":False,"reason":"Missing evaluation evidence"}
    numeric=("expectancy_per_stake","brier_score","accuracy_pct_excluding_ties")
    for label,metrics in (("champion",champion),("challenger",challenger)):
        try:
            values=[float(metrics[key]) for key in numeric]
            interval=metrics["accuracy_wilson_95_pct"]
            bounds=[float(interval[0]),float(interval[1])]
        except (TypeError,ValueError,IndexError,KeyError):
            return {"promote":False,"reason":f"Invalid {label} evaluation evidence"}
        if not np.isfinite(values+bounds).all() or not (0<=values[2]<=100) or not (0<=values[1]<=1) or bounds[0]>bounds[1] or bounds[0]<0 or bounds[1]>1:
            return {"promote":False,"reason":f"Invalid {label} evaluation evidence"}
    if challenger["signals"]<min_signals:
        return {"promote":False,"reason":"Insufficient out-of-sample signals"}
    if challenger["accuracy_pct_excluding_ties"]<60.0:
        return {"promote":False,"reason":"Observed out-of-sample win rate is below 60%"}
    if challenger["accuracy_wilson_95_pct"][0]<=0.50:
        return {"promote":False,"reason":"Win-rate confidence lower bound does not clear 50%"}
    if challenger["expectancy_per_stake"]<=champion["expectancy_per_stake"]:
        return {"promote":False,"reason":"No improvement in payout-adjusted expectancy"}
    if challenger["brier_score"]>=champion["brier_score"]:
        return {"promote":False,"reason":"Probability calibration did not improve"}
    if challenger["accuracy_wilson_95_pct"][0] <= champion["accuracy_wilson_95_pct"][0]:
        return {"promote":False,"reason":"Lower confidence bound did not improve"}
    return {"promote":True,"reason":"All promotion gates passed; human approval still required"}

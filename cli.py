from __future__ import annotations
import argparse, json, sys
from pathlib import Path
import pandas as pd
from .features import make_features
from .engine import research_pair, predict_latest

ROOT=Path(__file__).resolve().parents[1]
def load_m1(pair):
    path=ROOT/"data"/f"{pair}_M1.csv"
    if not path.exists(): raise FileNotFoundError(f"Missing data file: {path}")
    d=pd.read_csv(path,parse_dates=["timestamp"])
    required={"timestamp","open","high","low","close"}
    if not required.issubset(d.columns): raise ValueError(f"{pair}: missing required CSV columns")
    d["timestamp"]=pd.to_datetime(d.timestamp,utc=True,errors="coerce")
    d=d.dropna(subset=["timestamp"]).set_index("timestamp").sort_index()
    if d.index.has_duplicates: raise ValueError(f"{pair}: duplicate timestamps; refusing to train")
    for c in ["open","high","low","close"]: d[c]=pd.to_numeric(d[c],errors="coerce")
    valid=(d[["open","high","low","close"]]>0).all(axis=1)
    valid &= d.high>=d[["open","close","low"]].max(axis=1)
    valid &= d.low<=d[["open","close"]].min(axis=1)
    d=d.loc[valid,["open","high","low","close"]]
    if len(d)<50000: raise ValueError(f"{pair}: insufficient clean M1 rows ({len(d)})")
    return d

def main():
    ap=argparse.ArgumentParser(description="PHOENIX 2.0 research and paper-alert engine")
    ap.add_argument("command",choices=["research","paper"])
    ap.add_argument("--pairs",nargs="+",default=["EURUSD","USDCAD"])
    ap.add_argument("--risk",type=float,default=0.0025)
    args=ap.parse_args()
    cfg=json.loads((ROOT/"config.json").read_text())
    cfg["risk_per_trade"]=args.risk
    reports={}
    for pair in args.pairs:
        try:
            m1=load_m1(pair)
            f=make_features(m1)
            if args.command=="research":
                reports[pair]=research_pair(pair,f,cfg,ROOT/"models_v2")
            else:
                model=ROOT/"models_v2"/f"{pair}.json"
                if not model.exists(): raise FileNotFoundError(f"{model} missing; run research first")
                ts=f.index[-1]
                age=(pd.Timestamp.now(tz="UTC")-ts).total_seconds()/60
                if age<0 or age>20: raise ValueError(f"Latest completed candle is stale/future dated ({age:.1f} minutes)")
                signal=predict_latest(f.dropna(subset=__import__("phoenix2.features",fromlist=["FEATURES"]).FEATURES+["atr","h1_trend","h4_trend"]),model)
                reports[pair]={"timestamp":str(ts),"data_age_minutes":age,**signal,
                               "mode":"PAPER ALERT ONLY — NO BROKER ORDERS"}
                if signal["signal"]!="NO TRADE":
                    p=ROOT/"reports_v2"; p.mkdir(exist_ok=True)
                    journal=p/"paper_alerts.jsonl"
                    with journal.open("a") as fp: fp.write(json.dumps({"pair":pair,**reports[pair]})+"\\n")
        except Exception as e:
            reports[pair]={"status":"BLOCKED","reason":str(e)}
    out=ROOT/("reports_v2" if args.command=="paper" else "reports_v2")
    out.mkdir(exist_ok=True)
    name="paper_latest.json" if args.command=="paper" else "research_summary.json"
    (out/name).write_text(json.dumps(reports,indent=2,allow_nan=False))
    print(json.dumps(reports,indent=2))
    if any(v.get("status")=="BLOCKED" for v in reports.values()): sys.exit(2)
if __name__=="__main__": main()

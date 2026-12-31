from __future__ import annotations
import argparse, json
import pandas as pd
from .engine import research

def main():
    ap=argparse.ArgumentParser(description="PHOENIX 3 independent research engine")
    ap.add_argument("command",choices=["research"])
    ap.add_argument("--csv",required=True)
    ap.add_argument("--pair",required=True,choices=["EURUSD"])
    ap.add_argument("--expiry-bars",type=int,choices=[1],default=1)
    ap.add_argument("--payout",type=float,required=True)
    ap.add_argument("--neutral-move",type=float,default=0.0)
    ap.add_argument("--output",default="models_phoenix3")
    a=ap.parse_args()
    d=pd.read_csv(a.csv,parse_dates=["timestamp"])
    d["timestamp"]=pd.to_datetime(d.timestamp,utc=True,errors="raise")
    d=d.set_index("timestamp").sort_index()
    result=research(a.pair,d,a.payout,a.expiry_bars,a.neutral_move,a.output)
    print(json.dumps(result,indent=2))
if __name__=="__main__": main()

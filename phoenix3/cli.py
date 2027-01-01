from __future__ import annotations
import argparse, json
import pandas as pd
from .engine import research, SUPPORTED_PAIRS

def main():
    ap=argparse.ArgumentParser(description="PHOENIX 3 independent research engine")
    ap.add_argument("command",choices=["research"])
    ap.add_argument("--csv",required=True,help="M15 feature candles CSV")
    ap.add_argument("--m1-csv",required=True,help="M1 execution candles CSV for 60s lead and exact 15m expiry")
    ap.add_argument("--pair",required=True,choices=SUPPORTED_PAIRS)
    ap.add_argument("--expiry-bars",type=int,choices=[1],default=1)
    ap.add_argument("--payout",type=float,required=True)
    ap.add_argument("--neutral-move",type=float,default=0.0)
    ap.add_argument("--output",default="models_phoenix3")
    a=ap.parse_args()
    d=pd.read_csv(a.csv,parse_dates=["timestamp"])
    d["timestamp"]=pd.to_datetime(d.timestamp,utc=True,errors="raise")
    d=d.set_index("timestamp").sort_index()
    m1=pd.read_csv(a.m1_csv,parse_dates=["timestamp"])
    m1["timestamp"]=pd.to_datetime(m1.timestamp,utc=True,errors="raise")
    m1=m1.set_index("timestamp").sort_index()
    result=research(a.pair,d,a.payout,a.expiry_bars,a.neutral_move,a.output,
                    feed_type="USER_SUPPLIED_CSV",execution_m1=m1)
    print(json.dumps(result,indent=2))
if __name__=="__main__": main()

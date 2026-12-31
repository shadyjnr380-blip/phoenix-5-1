from __future__ import annotations
import argparse, json
from pathlib import Path
from .otc_data import download_otc_history, load_otc_csv
from .engine import research

DEFAULT_SYMBOLS=["EURUSD_otc","GBPUSD_otc","USDJPY_otc","AUDUSD_otc","USDCAD_otc"]

def main():
    ap=argparse.ArgumentParser(description="Train PHOENIX on Pocket Option OTC history only")
    ap.add_argument("--symbols",nargs="+",default=DEFAULT_SYMBOLS)
    ap.add_argument("--days",type=int,default=365)
    ap.add_argument("--timeframe",type=int,choices=[60,300],default=60)
    ap.add_argument("--expiry-bars",type=int,default=1)
    ap.add_argument("--payout",type=float,default=.80)
    ap.add_argument("--data-dir",default="data_otc")
    ap.add_argument("--models-dir",default="models_phoenix3_otc")
    ap.add_argument("--csv",help="Train from an existing licensed OTC CSV instead of downloading")
    a=ap.parse_args()
    if a.csv:
        symbol=Path(a.csv).name.split("_")[0]
        sources={symbol:load_otc_csv(a.csv)}
    else:
        downloaded=download_otc_history(a.symbols,a.days,a.timeframe,a.data_dir)
        print(json.dumps(downloaded,indent=2))
        sources={}
        for symbol,info in downloaded.items():
            if info.get("status")=="downloaded":
                sources[symbol]=load_otc_csv(info["file"])
    if not sources: raise RuntimeError("No qualifying Pocket Option OTC history was available")
    for symbol,candles in sources.items():
        report=research(symbol,candles,payout=a.payout,expiry_bars=a.expiry_bars,
            neutral_move=0.0,output_dir=a.models_dir,feed_type="POCKET_OPTION_OTC / OTCHARTS")
        print(json.dumps({"symbol":symbol,"test":report["test"],"thresholds":report["thresholds"]},indent=2))

if __name__=="__main__": main()

import argparse, logging, json
from .common import ROOT, load_config, setup_logging
from .data import load_pair, build_timeframes
from .features import make_features
from .model import LogisticModel
from .train import train_all
from .backtest import run_backtest

def main():
    parser=argparse.ArgumentParser(description="PHOENIX 5.0 Forex research brain")
    parser.add_argument("command",choices=["download","train","backtest","paper","all"])
    parser.add_argument("--cached",action="store_true",help="Use existing M1 CSV cache where available.")
    args=parser.parse_args()
    setup_logging()
    cfg=load_config()
    if args.command=="download":
        for p in cfg["pairs"]:
            load_pair(p,cfg["history_days"],cfg["download_batch_days"],refresh=not args.cached)
    elif args.command=="train":
        train_all(cfg,refresh=not args.cached)
    elif args.command=="backtest":
        for pair in cfg["pairs"]:
            try:
                m1=load_pair(pair,cfg["history_days"],cfg["download_batch_days"],refresh=not args.cached)
                f=make_features(build_timeframes(m1)).dropna()
                model_path=ROOT/"models"/f"{pair}.json"
                if not model_path.exists():
                    logging.warning("%s model missing; run train first.",pair); continue
                model=LogisticModel.load(model_path)
                run_backtest(pair,f,model,cfg)
            except Exception as exc:
                logging.exception("%s backtest skipped: %s",pair,exc)
    elif args.command=="paper":
        from .paper import paper_loop
        paper_loop(cfg)
    elif args.command=="all":
        train_all(cfg,refresh=not args.cached)
        for pair in cfg["pairs"]:
            try:
                m1=load_pair(pair,cfg["history_days"],cfg["download_batch_days"],refresh=False)
                f=make_features(build_timeframes(m1)).dropna()
                model_path=ROOT/"models"/f"{pair}.json"
                if not model_path.exists():
                    continue
                model=LogisticModel.load(model_path)
                run_backtest(pair,f,model,cfg)
            except Exception as exc:
                logging.exception("%s combined run skipped: %s",pair,exc)
    logging.info("Command finished.")

if __name__=="__main__":
    main()

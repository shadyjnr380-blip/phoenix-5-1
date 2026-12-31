import logging, json
from .data import load_pair, build_timeframes
from .features import make_features
from .model import train_pair_model
from .common import ROOT

def train_all(cfg, refresh=True):
    reports={}
    for pair in cfg["pairs"]:
        try:
            logging.info("Preparing training data for %s",pair)
            m1=load_pair(pair,cfg["history_days"],cfg["download_batch_days"],refresh=refresh)
            tfs=build_timeframes(m1)
            f=make_features(tfs)
            model,metrics,X,y=train_pair_model(f,pair)
            reports[pair]={"status":"trained", **metrics}
        except Exception as exc:
            logging.exception("%s training skipped: %s",pair,exc)
            reports[pair]={"status":"failed","error":str(exc)}
    (ROOT/"reports").mkdir(exist_ok=True)
    with open(ROOT/"reports"/"training_summary.json","w") as fp:
        json.dump(reports,fp,indent=2)
    return reports

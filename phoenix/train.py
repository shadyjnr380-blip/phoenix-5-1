import logging, json
from .data import load_pair, build_timeframes
from .features import make_features
from .model import train_pair_model
from .common import ROOT

def train_all(cfg, refresh=True):
    reports={}
    for pair in cfg["pairs"]:
        model_path = ROOT / "models" / f"{pair}.json"
        model_path.parent.mkdir(parents=True, exist_ok=True)
        model_path.unlink(missing_ok=True)
        try:
            logging.info("Preparing training data for %s",pair)
            m1=load_pair(pair,cfg["history_days"],cfg["download_batch_days"],refresh=refresh)
            tfs=build_timeframes(m1)
            f=make_features(tfs)
            model,metrics,X,y=train_pair_model(f,pair,cfg)
            reports[pair]={"status":"trained", **metrics}
        except Exception as exc:
            logging.exception("%s training skipped: %s",pair,exc)
            reports[pair]={"status":"failed","error":str(exc)}
    (ROOT/"reports").mkdir(exist_ok=True)
    with open(ROOT/"reports"/"training_summary.json","w") as fp:
        json.dump(reports,fp,indent=2)
    failed = [pair for pair, result in reports.items()
              if result.get("status") != "trained"]
    if failed:
        raise RuntimeError(
            "Training incomplete; startup blocked for: " + ", ".join(failed)
        )
    return reports

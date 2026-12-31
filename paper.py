import logging, time
import pandas as pd
from .common import ROOT, is_session, pip_size
from .data import load_pair, build_timeframes
from .features import make_features, FEATURES
from .model import LogisticModel
from .risk import size_lots

def paper_loop(cfg):
    logging.info("Paper mode started. No broker orders are sent.")
    (ROOT/"reports").mkdir(exist_ok=True)
    journal=ROOT/"reports"/"paper_signals.csv"
    while True:
        try:
            for pair in cfg["pairs"]:
                try:
                    m1=load_pair(pair, days=10, batch_days=5, refresh=True)
                    tfs=build_timeframes(m1)
                    f=make_features(tfs).dropna(subset=FEATURES+["atr","h1_trend","h4_trend"])
                    if f.empty: continue
                    model_path=ROOT/"models"/f"{pair}.json"
                    if not model_path.exists():
                        logging.warning("%s: no trained model; skipping.",pair); continue
                    model=LogisticModel.load(model_path)
                    row=f.iloc[-1]
                    ts=f.index[-1]
                    if not is_session(ts,cfg): continue
                    p=float(model.predict_proba(f[FEATURES].iloc[[-1]].values)[0])
                    side=1 if p>=cfg["probability_threshold"] and row.h1_trend>0 and row.h4_trend>=0 else (
                        -1 if p<=1-cfg["probability_threshold"] and row.h1_trend<0 and row.h4_trend<=0 else 0)
                    if side==0: continue
                    entry=float(row.close)
                    stop=entry-side*cfg["stop_atr"]*float(row.atr)
                    target=entry+side*cfg["target_atr"]*float(row.atr)
                    pip=pip_size(pair,cfg)
                    lots,risk_cash=size_lots(cfg["starting_balance"],cfg["risk_per_trade"],entry,stop,pair,pip)
                    if lots<0.01: continue
                    pip_value = (100000.0*pip if pair.endswith("USD")
                                 else 100000.0*pip/entry)
                    actual_risk_cash = lots*(abs(entry-stop)/pip)*pip_value
                    rec={"time":str(ts),"pair":pair,"side":"BUY" if side==1 else "SELL",
                         "probability_up":p,"entry_reference":entry,"stop":stop,
                         "target":target,"lots":lots,"risk_budget_usd":actual_risk_cash,
                         "status":"PAPER ALERT ONLY"}
                    logging.info("PAPER SIGNAL: %s",rec)
                    new=pd.DataFrame([rec])
                    if journal.exists():
                        old=pd.read_csv(journal)
                        if not ((old.pair==pair)&(old.time==str(ts))).any():
                            pd.concat([old,new],ignore_index=True).to_csv(journal,index=False)
                    else:
                        new.to_csv(journal,index=False)
                except Exception as exc:
                    logging.exception("%s paper analysis error: %s",pair,exc)
            time.sleep(int(cfg["paper_poll_minutes"])*60)
        except KeyboardInterrupt:
            logging.info("Paper mode stopped by user.")
            break
        except Exception:
            logging.exception("Paper loop recovered from error.")
            time.sleep(30)

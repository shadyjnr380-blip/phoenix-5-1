from __future__ import annotations
import json, math
from pathlib import Path
import numpy as np
import pandas as pd
from .features import FEATURES
from .model import Logistic, Platt

HORIZON=32
STOP_ATR=1.25
TARGET_ATR=2.0
MIN_TRAIN=500
MIN_VALIDATION_SIGNALS=25

def make_direction_labels(f: pd.DataFrame, side: int, horizon=HORIZON,
                          stop_atr=STOP_ATR, target_atr=TARGET_ATR):
    """Independent long/short labels. Entry is next candle open.
    Stop-first on same-candle double touches; timeouts are failures.
    """
    if side not in (-1,1): raise ValueError("side must be +1 or -1")
    y=np.full(len(f),np.nan,dtype=float)
    for i in range(len(f)-horizon-1):
        atr=float(f.atr.iloc[i])
        if not np.isfinite(atr) or atr<=0: continue
        entry=float(f.open.iloc[i+1])
        stop=entry-side*stop_atr*atr
        target=entry+side*target_atr*atr
        outcome=0.0
        for j in range(i+1,min(i+1+horizon,len(f))):
            hi=float(f.high.iloc[j]); lo=float(f.low.iloc[j])
            stop_hit = (lo<=stop) if side==1 else (hi>=stop)
            target_hit = (hi>=target) if side==1 else (lo<=target)
            if stop_hit: outcome=0.0; break
            if target_hit: outcome=1.0; break
        y[i]=outcome
    return pd.Series(y,index=f.index)

def _wilson(wins,n,z=1.959963984540054):
    if n<=0:return [0.0,0.0]
    p=wins/n; den=1+z*z/n
    mid=(p+z*z/(2*n))/den
    rad=z*math.sqrt((p*(1-p)+z*z/(4*n))/n)/den
    return [max(0,mid-rad),min(1,mid+rad)]

def _choose_threshold(p,y,cost_r):
    # Select only on validation. Minimum sample prevents tiny lucky samples.
    best=None
    for threshold in np.arange(0.52,0.851,0.01):
        mask=p>=threshold
        n=int(mask.sum())
        if n<MIN_VALIDATION_SIGNALS: continue
        outcomes=np.where(y[mask]>.5, TARGET_ATR/STOP_ATR, -1.0)-cost_r
        expectancy=float(outcomes.mean())
        if best is None or expectancy>best["expectancy_r"]:
            best={"threshold":round(float(threshold),3),"n":n,
                  "expectancy_r":expectancy,"win_rate":float((y[mask]>.5).mean())}
    return best

def _simulate(f, idx, p_buy, p_sell, buy_thr, sell_thr, cfg, pair):
    pip=float(cfg.get("pip_size",{}).get(pair,0.0001))
    spread=float(cfg.get("cost_pips",{}).get(pair,1.5))
    slippage=float(cfg.get("slippage_pips",0.3))
    cost_r=(spread+slippage)/(STOP_ATR*float(np.nanmedian(f.atr.loc[idx]))/pip)
    if not np.isfinite(cost_r): cost_r=0.0
    trades=[]; next_free=0
    pos={t:i for i,t in enumerate(f.index)}
    for k,ts in enumerate(idx):
        i=pos[ts]
        if i<next_free or i+1>=len(f): continue
        row=f.iloc[i]
        # Require multi-timeframe trend agreement and momentum alignment.
        buy_ok=(p_buy[k]>=buy_thr and row.h1_trend>0 and row.h4_trend>0
                and row.ema_gap>0 and row.ret16>0)
        sell_ok=(p_sell[k]>=sell_thr and row.h1_trend<0 and row.h4_trend<0
                 and row.ema_gap<0 and row.ret16<0)
        if not (buy_ok or sell_ok): continue
        side=1 if buy_ok and (not sell_ok or p_buy[k]>=p_sell[k]) else -1
        entry_i=i+1; entry=float(f.open.iloc[entry_i]); atr=float(row.atr)
        if not np.isfinite(atr) or atr<=0: continue
        stop=entry-side*STOP_ATR*atr
        target=entry+side*TARGET_ATR*atr
        end=min(len(f)-1,entry_i+HORIZON)
        exit_price=float(f.close.iloc[end]); reason="TIME"
        for j in range(entry_i,end+1):
            hi=float(f.high.iloc[j]); lo=float(f.low.iloc[j])
            sh=(lo<=stop) if side==1 else (hi>=stop)
            th=(hi>=target) if side==1 else (lo<=target)
            if sh: exit_price=stop; reason="STOP"; end=j; break
            if th: exit_price=target; reason="TARGET"; end=j; break
        gross_r=side*(exit_price-entry)/(STOP_ATR*atr)
        cost_this=(spread+slippage)*pip/(STOP_ATR*atr)
        net_r=gross_r-cost_this
        trades.append({"time":str(ts),"side":"BUY" if side==1 else "SELL",
                       "p_buy":float(p_buy[k]),"p_sell":float(p_sell[k]),
                       "entry":entry,"exit":exit_price,"reason":reason,
                       "gross_R":gross_r,"cost_R":cost_this,"net_R":net_r})
        next_free=end+1
    return trades

def _metrics(trades):
    if not trades:
        return {"trades":0,"win_rate_pct":0.0,"win_rate_95ci_pct":[0.0,0.0],
                "expectancy_R":0.0,"profit_factor":0.0,"max_drawdown_pct":0.0}
    r=np.array([t["net_R"] for t in trades],float)
    wins=int((r>0).sum()); gains=float(r[r>0].sum()); losses=float(-r[r<0].sum())
    eq=np.cumprod(1+0.0025*r)
    peak=np.maximum.accumulate(np.r_[1.0,eq])[1:]
    dd=float(np.max((peak-eq)/peak)*100) if len(eq) else 0.0
    return {"trades":len(r),"win_rate_pct":100*wins/len(r),
            "win_rate_95ci_pct":[100*x for x in _wilson(wins,len(r))],
            "expectancy_R":float(r.mean()),
            "profit_factor":float(gains/losses) if losses>0 else (None if gains==0 else "undefined_no_losses"),
            "max_drawdown_pct":dd,"net_R":float(r.sum()),
            "average_win_R":float(r[r>0].mean()) if wins else 0.0,
            "average_loss_R":float(r[r<0].mean()) if (r<0).any() else 0.0}

def research_pair(pair, f, cfg, outdir):
    f=f.dropna(subset=FEATURES+["atr","h1_trend","h4_trend"]).copy()
    if len(f)<1800:
        raise ValueError(f"{pair}: only {len(f)} usable feature rows; need at least 1,800 for this split")
    n=len(f); a=int(n*.60); b=int(n*.80)
    # Purge labels whose future outcome window crosses a split boundary.
    train_idx=f.index[:max(0,a-HORIZON-1)]
    val_idx=f.index[a:b-HORIZON-1]
    test_idx=f.index[b:]
    if min(len(train_idx),len(val_idx),len(test_idx))<100:
        raise ValueError(f"{pair}: insufficient purged train/validation/test rows")
    models={}; calibrators={}; thresholds={}; validation={}
    for name,side in (("BUY",1),("SELL",-1)):
        labels=make_direction_labels(f,side)
        yt=labels.reindex(train_idx).dropna()
        yv=labels.reindex(val_idx).dropna()
        if len(yt)<MIN_TRAIN or yt.nunique()<2 or len(yv)<100 or yv.nunique()<2:
            raise ValueError(f"{pair} {name}: insufficient two-class train/validation outcomes")
        model=Logistic().fit(f.loc[yt.index,FEATURES].to_numpy(),yt.to_numpy())
        raw=model.predict(f.loc[yv.index,FEATURES].to_numpy())
        cal=Platt().fit(raw,yv.to_numpy())
        pv=cal.predict(raw)
        # Cost in R uses median ATR in the validation period.
        pip=float(cfg.get("pip_size",{}).get(pair,0.0001))
        cost=float(cfg.get("cost_pips",{}).get(pair,1.5))+float(cfg.get("slippage_pips",0.3))
        cost_r=cost*pip/(STOP_ATR*float(f.loc[yv.index,"atr"].median()))
        selected=_choose_threshold(pv,yv.to_numpy(),cost_r)
        if selected is None:
            raise ValueError(f"{pair} {name}: no validation threshold had {MIN_VALIDATION_SIGNALS}+ signals")
        models[name]=model; calibrators[name]=cal; thresholds[name]=selected["threshold"]
        validation[name]={"threshold":selected["threshold"],"validation_signals":selected["n"],
                          "validation_expectancy_R":selected["expectancy_r"],
                          "validation_win_rate_pct":100*selected["win_rate"]}
    # Save test is never used for fitting, calibration or threshold selection.
    pb=calibrators["BUY"].predict(models["BUY"].predict(f.loc[test_idx,FEATURES].to_numpy()))
    ps=calibrators["SELL"].predict(models["SELL"].predict(f.loc[test_idx,FEATURES].to_numpy()))
    trades=_simulate(f,test_idx,pb,ps,thresholds["BUY"],thresholds["SELL"],cfg,pair)
    metrics=_metrics(trades)
    metrics.update({"pair":pair,"method":"independent_directional_logistic",
                    "feature_rows":n,"train_rows":len(train_idx),
                    "validation_rows":len(val_idx),"untouched_test_rows":len(test_idx),
                    "buy_threshold":thresholds["BUY"],"sell_threshold":thresholds["SELL"],
                    "validation":validation,
                    "test_period_start":str(test_idx[0]),"test_period_end":str(test_idx[-1]),
                    "test_used_for_selection":False,
                    "note":"Observed historical test metrics are not a forecast or guarantee."})
    outdir=Path(outdir); outdir.mkdir(parents=True,exist_ok=True)
    # Persist model parameters for paper-alert mode.
    payload={"version":"2.0.0","pair":pair,"features":FEATURES,
             "stop_atr":STOP_ATR,"target_atr":TARGET_ATR,"horizon":HORIZON,
             "thresholds":thresholds,"models":{}}
    for name,m in models.items():
        c=calibrators[name]
        payload["models"][name]={"mean":m.mean.tolist(),"scale":m.scale.tolist(),
            "weights":m.w.tolist(),"bias":m.b,"cal_a":c.a,"cal_b":c.b}
    (outdir/f"{pair}.json").write_text(json.dumps(payload,indent=2,allow_nan=False))
    (outdir/f"{pair}_metrics.json").write_text(json.dumps(metrics,indent=2,allow_nan=False))
    pd.DataFrame(trades).to_csv(outdir/f"{pair}_test_trades.csv",index=False)
    return metrics

def predict_latest(f, model_file):
    p=json.loads(Path(model_file).read_text())
    if p.get("version")!="2.0.0" or p.get("features")!=FEATURES:
        raise ValueError("Model version/feature schema mismatch")
    x=f.iloc[[-1]][FEATURES].to_numpy(float)
    out={}
    for side in ("BUY","SELL"):
        m=p["models"][side]
        z=np.clip((x-np.asarray(m["mean"]))/np.asarray(m["scale"]),-8,8)
        raw=1/(1+np.exp(-np.clip(z@np.asarray(m["weights"])+m["bias"],-35,35)))
        q=float(raw[0])
        logit=np.log(np.clip(q,1e-5,1-1e-5)/(1-np.clip(q,1e-5,1-1e-5)))
        cal=float(1/(1+np.exp(-np.clip(m["cal_a"]*logit+m["cal_b"],-30,30))))
        out[side]=cal
    row=f.iloc[-1]
    buy=(out["BUY"]>=p["thresholds"]["BUY"] and row.h1_trend>0 and row.h4_trend>0 and row.ema_gap>0 and row.ret16>0)
    sell=(out["SELL"]>=p["thresholds"]["SELL"] and row.h1_trend<0 and row.h4_trend<0 and row.ema_gap<0 and row.ret16<0)
    signal="NO TRADE"
    if buy and (not sell or out["BUY"]>=out["SELL"]): signal="BUY"
    elif sell: signal="SELL"
    return {"signal":signal,"p_buy":out["BUY"],"p_sell":out["SELL"],
            "threshold_buy":p["thresholds"]["BUY"],"threshold_sell":p["thresholds"]["SELL"]}

import logging
import numpy as np
import pandas as pd
from .features import FEATURES
from .common import ROOT, is_session, pip_size
from .risk import size_lots

def daily_loss_limit_reached(day_pnl, day_start_equity, limit_pct):
    values = (day_pnl, day_start_equity, limit_pct)
    if not all(np.isfinite(float(v)) for v in values):
        raise ValueError("Daily-loss inputs must be finite.")
    day_pnl, day_start_equity, limit_pct = map(float, values)
    if day_start_equity <= 0 or not 0 < limit_pct <= 1:
        raise ValueError("Invalid daily-loss equity or limit.")
    return day_pnl <= -(day_start_equity * limit_pct)


def run_backtest(pair, feature_df, model, cfg):
    """Single untouched chronological test segment; no parameter tuning on test."""
    labels_n=len(feature_df)
    cut=int(labels_n*0.85)
    test=feature_df.iloc[cut:].copy()
    if len(test)<100:
        raise ValueError(f"{pair}: too little out-of-sample data.")
    probs=model.predict_proba(test[FEATURES].values)
    test["p_up"]=probs
    test["signal"]=0
    threshold=float(cfg["probability_threshold"])
    # Directional trend alignment plus model probability.
    test.loc[(test.p_up>=threshold)&(test.h1_trend>0)&(test.h4_trend>=0),"signal"]=1
    test.loc[(test.p_up<=1-threshold)&(test.h1_trend<0)&(test.h4_trend<=0),"signal"]=-1

    balance=float(cfg["starting_balance"])
    peak=balance
    max_dd=0.0
    trades=[]
    i=0
    daily_count={}
    daily_pnl={}
    daily_start_balance={}
    pip=pip_size(pair,cfg)
    cost=float(cfg["cost_pips"].get(pair,1.5))

    while i < len(test)-2:
        row=test.iloc[i]
        ts=test.index[i]
        day=ts.date()
        daily_start_balance.setdefault(day, balance)
        if row.signal==0 or not is_session(ts,cfg):
            i+=1; continue
        if daily_count.get(day,0)>=cfg["max_trades_per_day"]:
            i+=1; continue
        if daily_loss_limit_reached(daily_pnl.get(day, 0.0), daily_start_balance[day], cfg["max_daily_loss_pct"]):
            i+=1; continue

        side=int(row.signal)
        entry_i=i+1
        entry=float(test.open.iloc[entry_i])
        atr=float(row.atr)
        if not np.isfinite(atr) or atr<=0:
            i+=1; continue
        sl_dist=cfg["stop_atr"]*atr
        tp_dist=cfg["target_atr"]*atr
        stop=entry-side*sl_dist
        target=entry+side*tp_dist
        lots,risk_cash=size_lots(balance,cfg["risk_per_trade"],entry,stop,pair,pip)
        if lots<0.01:
            i+=1; continue
        # Lot rounding can reduce risk below the requested budget.
        pip_value = (100000.0*pip if pair.endswith("USD")
                     else 100000.0*pip/entry)
        actual_risk_cash = lots * (sl_dist/pip) * pip_value

        exit_price=None; reason="TIME"
        exit_i=min(len(test)-1,entry_i+cfg["max_holding_bars"])
        for j in range(entry_i,exit_i+1):
            trade_day = test.index[j].date()
            daily_start_balance.setdefault(trade_day, balance)
            hi=float(test.high.iloc[j]); lo=float(test.low.iloc[j])
            if side==1:
                sh=lo<=stop; th=hi>=target
            else:
                sh=hi>=stop; th=lo<=target
            if sh: exit_price=stop; reason="STOP"; exit_i=j; break
            if th: exit_price=target; reason="TARGET"; exit_i=j; break
        if exit_price is None:
            exit_price=float(test.close.iloc[exit_i])
        gross_pips=side*(exit_price-entry)/pip
        net_pips=gross_pips-cost
        stop_pips=sl_dist/pip
        r=net_pips/stop_pips
        pnl=actual_risk_cash*r
        exit_day = test.index[exit_i].date()
        daily_start_balance.setdefault(exit_day, balance)
        balance+=pnl
        peak=max(peak,balance)
        dd=(peak-balance)/peak*100 if peak>0 else 100
        max_dd=max(max_dd,dd)
        daily_count[day]=daily_count.get(day,0)+1
        daily_pnl[exit_day]=daily_pnl.get(exit_day,0)+pnl
        trades.append({
            "pair":pair,"signal_time":ts,"side":"BUY" if side==1 else "SELL",
            "probability_up":float(row.p_up),"entry":entry,"exit":exit_price,
            "reason":reason,"gross_pips":gross_pips,"net_pips":net_pips,
            "R":r,"risk_usd":actual_risk_cash,"pnl":pnl,"balance":balance,"drawdown_pct":dd
        })
        i=exit_i+1

    out=pd.DataFrame(trades)
    max_daily_loss_pct = max(
        (max(0.0, -pnl) / daily_start_balance[day] * 100
         for day, pnl in daily_pnl.items()
         if daily_start_balance.get(day, 0) > 0),
        default=0.0
    )
    if out.empty:
        metrics={"trades":0,"win_rate_pct":0.0,"profit_factor":0.0,
                 "max_drawdown_pct":0.0,"max_daily_loss_pct":max_daily_loss_pct,"ending_balance":balance}
    else:
        wins=out[out.pnl>0]; losses=out[out.pnl<0]
        gp=wins.pnl.sum(); gl=abs(losses.pnl.sum())
        metrics={
            "trades":len(out),
            "win_rate_pct":100*len(wins)/len(out),
            "profit_factor":float(gp/gl) if gl else float("inf"),
            "net_profit":float(out.pnl.sum()),
            "ending_balance":float(balance),
            "max_drawdown_pct":float(max_dd),
            "max_daily_loss_pct":float(max_daily_loss_pct),
            "average_R":float(out["R"].mean())
        }
    ROOT.joinpath("reports").mkdir(parents=True, exist_ok=True)
    out.to_csv(ROOT/"reports"/f"{pair}_oos_trades.csv",index=False)
    logging.info("%s OOS backtest: %s",pair,metrics)
    return metrics

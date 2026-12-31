from __future__ import annotations
import math
import numpy as np

def purged_partitions(n: int, horizon: int):
    """Chronological 60/15/10/15 partitions with a full label-horizon gap."""
    if n < 1500 or horizon < 1:
        raise ValueError("Need at least 1,500 rows and a positive label horizon")
    a,b,c = int(n*.60),int(n*.75),int(n*.85)
    parts = {
        "train": np.arange(0,max(0,a-horizon)),
        "calibration": np.arange(a,min(b-horizon,n)),
        "selection": np.arange(b,min(c-horizon,n)),
        "test": np.arange(c,n)
    }
    if min(map(len,parts.values())) < 50:
        raise ValueError("Insufficient rows after purging")
    return parts

def wilson(wins: int, n: int, z: float=1.959963984540054):
    if n <= 0: return [0.0,0.0]
    p=wins/n; d=1+z*z/n
    m=(p+z*z/(2*n))/d
    r=z*math.sqrt((p*(1-p)+z*z/(4*n))/n)/d
    return [max(0,m-r),min(1,m+r)]

def classification_report(y, pred, probs, payout: float):
    y=np.asarray(y,int); pred=np.asarray(pred,int); probs=np.asarray(probs,float)
    valid=pred!=1
    wins=int((pred[valid]==y[valid]).sum()); n=int(valid.sum())
    accuracy=wins/n if n else 0.0
    # payout is net profit per unit stake on a win; loss is -1.
    ev=float(np.mean(np.where(pred[valid]==y[valid],payout,-1.0))) if n else 0.0
    return {
        "signals":n,"coverage_pct":100*n/len(y) if len(y) else 0.0,
        "accuracy_pct":100*accuracy,"accuracy_wilson_95_pct":[100*x for x in wilson(wins,n)],
        "payout_adjusted_expectancy_per_stake":ev,
        "brier_score":float(np.mean((probs-np.eye(3)[y])**2)) if len(y) else None
    }

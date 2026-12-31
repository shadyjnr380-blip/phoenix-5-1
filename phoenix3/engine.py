from __future__ import annotations
import json
from pathlib import Path
import numpy as np
import pandas as pd
from joblib import dump
from sklearn.ensemble import HistGradientBoostingClassifier, ExtraTreesClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.calibration import CalibratedClassifierCV
from sklearn.metrics import log_loss
from .features import FEATURES
from .validation import purged_partitions, wilson

CLASSES=np.array([-1,0,1]) # SELL, WAIT/neutral, BUY

def make_labels(close: pd.Series, expiry_bars: int, neutral_move: float):
    if expiry_bars < 1 or neutral_move < 0:
        raise ValueError("Invalid expiry or neutral band")
    future=close.shift(-expiry_bars)
    ret=(future/close)-1
    y=pd.Series(np.nan,index=close.index,dtype=float)
    y.loc[ret > neutral_move]=1
    y.loc[ret < -neutral_move]=-1
    y.loc[ret.between(-neutral_move,neutral_move)]=0
    # Never create labels by jumping across a missing candle/session gap.
    if isinstance(close.index,pd.DatetimeIndex) and len(close)>2:
        deltas=close.index.to_series().diff().dt.total_seconds()
        step=float(deltas[deltas>0].median())
        if np.isfinite(step) and step>0:
            future_times=pd.Series(close.index,index=close.index).shift(-expiry_bars)
            elapsed=(future_times-close.index.to_series()).dt.total_seconds()
            y.loc[elapsed.ne(step*expiry_bars)]=np.nan
    return y

def _models(seed=41):
    return {
      "logistic":make_pipeline(SimpleImputer(strategy="median"),StandardScaler(),
          LogisticRegression(C=.12,max_iter=2000,class_weight="balanced",random_state=seed)),
      "extra_trees":make_pipeline(SimpleImputer(strategy="median"),
          ExtraTreesClassifier(n_estimators=350,min_samples_leaf=12,max_features=.75,
             class_weight="balanced",n_jobs=-1,random_state=seed)),
      "hist_gradient":make_pipeline(SimpleImputer(strategy="median"),
          HistGradientBoostingClassifier(max_iter=220,learning_rate=.045,max_leaf_nodes=15,
             l2_regularization=2.0,min_samples_leaf=30,random_state=seed))
    }

def _align_proba(model, X):
    raw=model.predict_proba(X)
    out=np.full((len(X),3),1e-6)
    for j,c in enumerate(model.classes_):
        out[:,int(c)+1]=raw[:,j]
    out/=out.sum(axis=1,keepdims=True)
    return out

def _metrics(y, p, chosen, payout):
    mask=chosen!=0
    n=int(mask.sum()); wins=int((chosen[mask]==y[mask]).sum()) if n else 0
    ev=float(np.mean(np.where(chosen[mask]==y[mask],payout,-1.0))) if n else 0.0
    return {"rows":int(len(y)),"signals":n,"coverage_pct":100*n/len(y) if len(y) else 0.0,
      "wins":wins,"accuracy_pct":100*wins/n if n else 0.0,
      "accuracy_wilson_95_pct":[100*x for x in wilson(wins,n)],
      "expectancy_per_stake":ev,
      "brier_score":float(np.mean((p-np.eye(3)[y.astype(int)+1])**2)),
      "log_loss":float(log_loss(y,p,labels=[-1,0,1]))}

def research(pair: str, candles: pd.DataFrame, payout=.80, expiry_bars=1, neutral_move=0.0,
             output_dir="models_phoenix3", feed_type="UNSPECIFIED"):
    if not 0 < payout <= 1: raise ValueError("payout must be in (0,1]")
    if not {"open","high","low","close"}.issubset(candles.columns):
        raise ValueError("Input needs OHLCV columns")
    from .features import make_features
    f=make_features(candles)
    labels=make_labels(candles.close,expiry_bars,neutral_move)
    data=f[FEATURES].replace([np.inf,-np.inf],np.nan)
    valid=labels.notna() & data.notna().all(axis=1)
    data,labels=data.loc[valid],labels.loc[valid].astype(int)
    # Preserve the original event horizon in row positions for conservative purge.
    parts=purged_partitions(len(data),expiry_bars)
    X=data.to_numpy(); y=labels.to_numpy()
    tr,ca,se,te=(parts[k] for k in ("train","calibration","selection","test"))
    fitted={}; calibration_maps={}; val_scores={}
    for name,model in _models().items():
        model.fit(X[tr],y[tr])
        p=_align_proba(model,X[ca])
        # Independent calibration segment; no test rows enter calibration.
        from sklearn.isotonic import IsotonicRegression
        calibrated=np.zeros_like(p); maps={}
        for k in range(3):
            truth=(y[ca]==CLASSES[k]).astype(int)
            if truth.min()==truth.max():
                maps[str(k)]={"x":[0.0,1.0],"y":[0.0,1.0]}
            else:
                iso=IsotonicRegression(out_of_bounds="clip").fit(p[:,k],truth)
                maps[str(k)]={"x":iso.X_thresholds_.tolist(),"y":iso.y_thresholds_.tolist()}
            calibrated[:,k]=np.interp(p[:,k],maps[str(k)]["x"],maps[str(k)]["y"])
        calibrated=np.clip(calibrated,1e-5,None)
        calibrated/=calibrated.sum(axis=1,keepdims=True)
        calibration_maps[name]=maps
        val_scores[name]=float(np.mean((calibrated-np.eye(3)[y[ca]+1])**2))
        fitted[name]=model
    # Validation-only ensemble weights; exponential weighting penalizes weak models.
    scores=np.array([val_scores[k] for k in fitted])
    weights=np.exp(-(scores-scores.min())/.002)
    weights/=weights.sum()
    names=list(fitted)
    # Threshold chosen on separate selection block, never on final test.
    selection_probs=np.zeros((len(se),3))
    for w,name in zip(weights,names):
        p=_align_proba(fitted[name],X[se])
        # Calibrator maps are estimated on calibration set.
        cp=np.zeros_like(p)
        for k in range(3):
            m=calibration_maps[name][str(k)]
            cp[:,k]=np.interp(p[:,k],m["x"],m["y"])
        cp=np.clip(cp,1e-5,None); cp/=cp.sum(axis=1,keepdims=True)
        selection_probs+=w*cp
    break_even=1/(1+payout)
    thresholds={}
    for side,col in (("SELL",0),("BUY",2)):
        best=None
        for threshold in np.arange(max(.50,break_even),.951,.01):
            mask=selection_probs[:,col]>=threshold
            n=int(mask.sum())
            if n<30: continue
            correct=int((y[se][mask]==CLASSES[col]).sum())
            lo=wilson(correct,n)[0]
            ev=(correct*payout-(n-correct))/n
            # Demand positive point EV and a lower confidence bound above break-even.
            if ev>0 and lo>break_even and (best is None or ev>best["ev"]):
                best={"threshold":round(float(threshold),3),"ev":float(ev),"n":n,"wilson_low":lo}
        thresholds[side]=best
    # Final untouched forward test.
    test_probs=np.zeros((len(te),3))
    for w,name in zip(weights,names):
        p=_align_proba(fitted[name],X[te])
        # Fit deterministic calibrators again on the calibration partition only.
        cp=np.zeros_like(p)
        for k in range(3):
            m=calibration_maps[name][str(k)]
            cp[:,k]=np.interp(p[:,k],m["x"],m["y"])
        cp=np.clip(cp,1e-5,None); cp/=cp.sum(axis=1,keepdims=True)
        test_probs+=w*cp
    decision=np.zeros(len(te),dtype=int)
    for side,col in ((-1,0),(1,2)):
        spec=thresholds["SELL" if side==-1 else "BUY"]
        if spec: decision[test_probs[:,col]>=spec["threshold"]]=side
    # Conflicting equal-strength sides become WAIT.
    conflict=(test_probs[:,0]>= (thresholds["SELL"] or {}).get("threshold",2)) & (test_probs[:,2]>= (thresholds["BUY"] or {}).get("threshold",2))
    decision[conflict]=0
    report={"version":"3.0.0","pair":pair,"feed_type":feed_type,
      "expiry_bars":expiry_bars,"payout_net":payout,"break_even_probability":break_even,
      "features":FEATURES,"class_order":["SELL","WAIT","BUY"],
      "model_validation_brier":val_scores,"ensemble_weights":dict(zip(names,map(float,weights))),
      "thresholds":thresholds,"calibration_maps":calibration_maps,"test_start":str(data.index[te[0]]),"test_end":str(data.index[te[-1]]),
      "test_used_for_training_or_selection":False,
      "test":_metrics(y[te],test_probs,decision,payout),
      "warning":"Results only validate the exact feed_type recorded here. Research results are not a guarantee."}
    out=Path(output_dir); out.mkdir(parents=True,exist_ok=True)
    for name,model in fitted.items(): dump(model,out/f"{pair}_{name}.joblib")
    (out/f"{pair}_report.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    pd.DataFrame({"timestamp":data.index[te].astype(str),"actual":y[te],
      "p_sell":test_probs[:,0],"p_wait":test_probs[:,1],"p_buy":test_probs[:,2],
      "decision":decision}).to_csv(out/f"{pair}_oos.csv",index=False)
    return report


def predict_latest(pair: str, candles: pd.DataFrame, model_dir="models_phoenix3"):
    """Return a calibrated shadow signal. WAIT when no validated threshold exists."""
    from joblib import load
    from .features import make_features
    root=Path(model_dir)
    report=json.loads((root/f"{pair}_report.json").read_text())
    f=make_features(candles).dropna(subset=FEATURES)
    if f.empty: raise ValueError("No complete feature row available")
    x=f[FEATURES].iloc[[-1]].to_numpy()
    names=list(report["ensemble_weights"])
    probs=np.zeros((1,3))
    for name in names:
        model=load(root/f"{pair}_{name}.joblib")
        raw=_align_proba(model,x)[0]
        cp=np.array([np.interp(raw[k],report["calibration_maps"][name][str(k)]["x"],
                         report["calibration_maps"][name][str(k)]["y"]) for k in range(3)])
        cp=np.clip(cp,1e-5,None); cp/=cp.sum()
        probs[0]+=report["ensemble_weights"][name]*cp
    p=probs[0]
    decision="WAIT"; candidates=[]
    for key,col,side in (("SELL",0,"SELL"),("BUY",2,"BUY")):
        spec=report["thresholds"].get(key)
        if spec and p[col]>=spec["threshold"]: candidates.append((p[col],side))
    if candidates:
        candidates.sort(reverse=True)
        if len(candidates)==1 or (candidates[0][0]-candidates[1][0])>=0.02:
            decision=candidates[0][1]
    return {"pair":pair,"signal":decision,"p_sell":float(p[0]),
            "p_wait":float(p[1]),"p_buy":float(p[2]),
            "thresholds":report["thresholds"],"feed_type":report["feed_type"],
            "mode":"SHADOW / PAPER ONLY"}

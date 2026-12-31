
import json
import logging
import os
from pathlib import Path
import numpy as np
from .features import FEATURES, make_labels
from .common import ROOT

class LogisticModel:
    """Small NumPy logistic regression with strict validation."""
    def __init__(self, lr=0.05, epochs=1200, l2=0.01):
        if not np.isfinite(lr) or lr <= 0:
            raise ValueError("lr must be positive and finite")
        if not isinstance(epochs, int) or epochs < 1:
            raise ValueError("epochs must be a positive integer")
        if not np.isfinite(l2) or l2 < 0:
            raise ValueError("l2 must be finite and non-negative")
        self.lr, self.epochs, self.l2 = float(lr), epochs, float(l2)
        self.mean = self.scale = self.weights = None
        self.bias = 0.0

    @staticmethod
    def sigmoid(z):
        return 1 / (1 + np.exp(-np.clip(z, -30, 30)))

    @staticmethod
    def _check_X(X):
        X = np.asarray(X, dtype=float)
        if X.ndim != 2 or len(X) == 0 or X.shape[1] != len(FEATURES):
            raise ValueError("X has invalid dimensions or is empty")
        if not np.isfinite(X).all():
            raise ValueError("X contains NaN or infinite values")
        return X

    def fit(self, X, y):
        X = self._check_X(X)
        y = np.asarray(y, dtype=float)
        if y.ndim != 1 or len(y) != len(X):
            raise ValueError("y must match X rows")
        if not np.isfinite(y).all() or not np.isin(y, [0, 1]).all():
            raise ValueError("Labels must be finite binary values")
        if len(np.unique(y)) != 2:
            raise ValueError("Training requires both label classes")

        self.mean = X.mean(axis=0)
        self.scale = X.std(axis=0)
        self.scale[self.scale < 1e-9] = 1.0
        X = np.clip((X-self.mean)/self.scale, -8, 8)
        self.weights = np.zeros(X.shape[1])
        self.bias = 0.0
        pos, neg = (y == 1).sum(), (y == 0).sum()
        sw = np.where(y == 1, 0.5/pos, 0.5/neg)
        sw /= sw.mean()

        for _ in range(self.epochs):
            p = self.sigmoid(X @ self.weights + self.bias)
            err = (p-y)*sw
            self.weights -= self.lr*((X.T @ err)/len(y)+self.l2*self.weights)
            self.bias -= self.lr*err.mean()
        return self

    def predict_proba(self, X):
        if self.weights is None:
            raise ValueError("Model has not been fitted")
        X = self._check_X(X)
        X = np.clip((X-self.mean)/self.scale, -8, 8)
        return self.sigmoid(X @ self.weights + self.bias)

    def save(self, path):
        if self.weights is None:
            raise ValueError("Cannot save an unfitted model")
        payload = {
            "features": FEATURES, "mean": self.mean.tolist(),
            "scale": self.scale.tolist(), "weights": self.weights.tolist(),
            "bias": float(self.bias), "lr": self.lr,
            "epochs": self.epochs, "l2": self.l2
        }
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(path.suffix+".tmp")
        with open(temp, "w", encoding="utf-8") as f:
            json.dump(payload, f, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)

    @classmethod
    def load(cls, path):
        try:
            with open(path, encoding="utf-8") as f:
                p = json.load(f)
            if p["features"] != FEATURES:
                raise ValueError("Feature schema mismatch")
            m = cls(p["lr"], p["epochs"], p["l2"])
            m.mean = np.asarray(p["mean"], dtype=float)
            m.scale = np.asarray(p["scale"], dtype=float)
            m.weights = np.asarray(p["weights"], dtype=float)
            m.bias = float(p["bias"])
            shape = (len(FEATURES),)
            if any(a.shape != shape for a in (m.mean,m.scale,m.weights)):
                raise ValueError("Invalid model array dimensions")
            if not all(np.isfinite(a).all() for a in (m.mean,m.scale,m.weights)):
                raise ValueError("Non-finite model values")
            if np.any(m.scale <= 0) or not np.isfinite(m.bias):
                raise ValueError("Invalid model scaler or bias")
            return m
        except (KeyError, TypeError, ValueError, OSError, json.JSONDecodeError) as e:
            raise ValueError(f"Invalid model file {path}: {e}") from e


def train_pair_model(feature_df, pair, cfg=None):
    """Chronological 70/15/15 split with a purged label horizon."""
    cfg = cfg or {}
    horizon = int(cfg.get("max_holding_bars", 32))
    reward_atr = float(cfg.get("target_atr", 3.0))
    risk_atr = float(cfg.get("stop_atr", 1.5))
    if horizon < 1 or reward_atr <= 0 or risk_atr <= 0:
        raise ValueError("Invalid label horizon or ATR barriers")
    if not feature_df.index.is_monotonic_increasing or feature_df.index.has_duplicates:
        raise ValueError(f"{pair}: timestamps must be sorted and unique")
    missing = set(FEATURES)-set(feature_df.columns)
    if missing:
        raise ValueError(f"{pair}: missing features {sorted(missing)}")

    labels = make_labels(
        feature_df, horizon=horizon,
        reward_atr=reward_atr, risk_atr=risk_atr
    )
    data = feature_df[FEATURES].copy()
    n = len(feature_df)
    boundary, boundary2 = int(n*.70), int(n*.85)
    train_end = max(0, boundary-horizon-1)
    val_end = max(boundary, boundary2-horizon-1)
    ti, vi = feature_df.index[:train_end], feature_df.index[boundary:val_end]
    tv = labels.reindex(ti).notna() & data.reindex(ti).notna().all(axis=1)
    vv = labels.reindex(vi).notna() & data.reindex(vi).notna().all(axis=1)
    X_train, y_train = data.reindex(ti).loc[tv], labels.reindex(ti).loc[tv]
    X_val, y_val = data.reindex(vi).loc[vv], labels.reindex(vi).loc[vv]

    if len(X_train)<500 or y_train.nunique()<2:
        raise ValueError(f"{pair}: insufficient training labels ({len(X_train)})")
    if len(X_val)<50 or y_val.nunique()<2:
        raise ValueError(f"{pair}: insufficient validation labels ({len(X_val)})")

    model = LogisticModel().fit(X_train.values, y_train.values)
    probs = model.predict_proba(X_val.values)
    metrics = {
        "labelled_training_examples": int(len(X_train)),
        "labelled_validation_examples": int(len(X_val)),
        "training_positive_rate": float(y_train.mean()),
        "validation_positive_rate": float(y_val.mean()),
        "validation_accuracy": float(((probs>=.5)==y_val.values).mean()),
        "validation_brier": float(np.mean((probs-y_val.values)**2)),
        "test_period_starts_at": str(feature_df.index[boundary])
    }
    out = ROOT/"models"/f"{pair}.json"
    model.save(out)
    with open(ROOT/"models"/f"{pair}_metrics.json","w") as f:
        json.dump(metrics,f,indent=2,allow_nan=False)
    logging.info("%s model validation: %s",pair,metrics)
    return model,metrics,X_train,y_train

import json
import logging
from pathlib import Path
import numpy as np
import pandas as pd
from .features import FEATURES, make_labels
from .common import ROOT

class LogisticModel:
    """Small NumPy logistic regression; no compiled ML dependency."""
    def __init__(self, lr=0.05, epochs=1200, l2=0.01):
        self.lr, self.epochs, self.l2 = lr, epochs, l2
        self.mean = None
        self.scale = None
        self.weights = None
        self.bias = 0.0

    @staticmethod
    def sigmoid(z):
        z = np.clip(z, -30, 30)
        return 1/(1+np.exp(-z))

    def fit(self, X, y):
        X = np.asarray(X, dtype=float)
        y = np.asarray(y, dtype=float)
        self.mean = np.nanmean(X, axis=0)
        self.scale = np.nanstd(X, axis=0)
        self.scale[self.scale < 1e-9] = 1.0
        X = (np.nan_to_num(X, nan=self.mean)-self.mean)/self.scale
        X = np.clip(X, -8, 8)
        self.weights = np.zeros(X.shape[1], dtype=float)
        self.bias = 0.0
        # Balanced class weights reduce majority-class domination.
        pos = max(1, int((y == 1).sum()))
        neg = max(1, int((y == 0).sum()))
        sw = np.where(y == 1, 0.5/pos, 0.5/neg)
        sw = sw / sw.mean()
        for _ in range(self.epochs):
            p = self.sigmoid(X @ self.weights + self.bias)
            err = (p-y)*sw
            gw = (X.T @ err)/len(y) + self.l2*self.weights
            gb = err.mean()
            self.weights -= self.lr*gw
            self.bias -= self.lr*gb
        return self

    def predict_proba(self, X):
        X = np.asarray(X, dtype=float)
        X = (np.nan_to_num(X, nan=self.mean)-self.mean)/self.scale
        X = np.clip(X, -8, 8)
        return self.sigmoid(X @ self.weights + self.bias)

    def save(self, path):
        payload = {
            "features": FEATURES,
            "mean": self.mean.tolist(),
            "scale": self.scale.tolist(),
            "weights": self.weights.tolist(),
            "bias": float(self.bias),
            "lr": self.lr, "epochs": self.epochs, "l2": self.l2
        }
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path,"w",encoding="utf-8") as f:
            json.dump(payload,f)

    @classmethod
    def load(cls, path):
        with open(path,"r",encoding="utf-8") as f:
            p=json.load(f)
        if p["features"] != FEATURES:
            raise ValueError("Saved model feature schema differs from this version.")
        m=cls(p["lr"],p["epochs"],p["l2"])
        m.mean=np.array(p["mean"],dtype=float)
        m.scale=np.array(p["scale"],dtype=float)
        m.weights=np.array(p["weights"],dtype=float)
        m.bias=float(p["bias"])
        return m

def train_pair_model(feature_df, pair):
    """
    Chronological split on raw candle positions:
      first 70%: fit
      next 15%: validation
      final 15%: untouched OOS test (used only by backtest).
    Purge the last label horizon from each training/validation segment so
    future barrier outcomes cannot cross split boundaries.
    """
    horizon = 32
    labels = make_labels(feature_df, horizon=horizon)
    data = feature_df[FEATURES].copy()
    n = len(feature_df)
    train_boundary = int(n * 0.70)
    validation_boundary = int(n * 0.85)

    train_end = max(0, train_boundary - horizon - 1)
    validation_end = max(train_boundary, validation_boundary - horizon - 1)

    train_index = feature_df.index[:train_end]
    validation_index = feature_df.index[train_boundary:validation_end]

    train_valid = labels.reindex(train_index).notna()
    train_valid &= data.reindex(train_index).notna().all(axis=1)
    val_valid = labels.reindex(validation_index).notna()
    val_valid &= data.reindex(validation_index).notna().all(axis=1)

    X_train = data.reindex(train_index).loc[train_valid]
    y_train = labels.reindex(train_index).loc[train_valid]
    X_val = data.reindex(validation_index).loc[val_valid]
    y_val = labels.reindex(validation_index).loc[val_valid]

    if len(X_train) < 500 or y_train.nunique() < 2:
        raise ValueError(f"{pair}: insufficient training labels ({len(X_train)}).")
    if len(X_val) < 50 or y_val.nunique() < 2:
        raise ValueError(f"{pair}: insufficient validation labels ({len(X_val)}).")

    model = LogisticModel().fit(X_train.values, y_train.values)
    probabilities = model.predict_proba(X_val.values)
    predictions = (probabilities >= 0.5).astype(int)
    accuracy = float((predictions == y_val.values).mean())
    brier = float(np.mean((probabilities - y_val.values) ** 2))

    metrics = {
        "labelled_training_examples": int(len(X_train)),
        "labelled_validation_examples": int(len(X_val)),
        "training_positive_rate": float(y_train.mean()),
        "validation_positive_rate": float(y_val.mean()),
        "validation_accuracy": accuracy,
        "validation_brier": brier,
        "test_period_starts_at": str(feature_df.index[validation_boundary])
    }

    out = ROOT / "models" / f"{pair}.json"
    model.save(out)
    with open(ROOT / "models" / f"{pair}_metrics.json", "w") as f:
        json.dump(metrics, f, indent=2)
    logging.info("%s model validation: %s", pair, metrics)
    return model, metrics, X_train, y_train

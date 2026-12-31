
import json
import numpy as np
import pytest
from phoenix.features import FEATURES
from phoenix.model import LogisticModel

def sample():
    rng=np.random.default_rng(42)
    X=rng.normal(size=(100,len(FEATURES)))
    return X,(X[:,0]>0).astype(int)

def test_rejects_nonfinite_features():
    X,y=sample()
    X[0,0]=np.nan
    with pytest.raises(ValueError):
        LogisticModel(epochs=5).fit(X,y)

def test_rejects_invalid_labels():
    X,y=sample()
    y[0]=2
    with pytest.raises(ValueError):
        LogisticModel(epochs=5).fit(X,y)

def test_requires_both_classes():
    X,y=sample()
    with pytest.raises(ValueError):
        LogisticModel(epochs=5).fit(X,np.zeros(len(y)))

def test_unfitted_model_cannot_predict():
    with pytest.raises(ValueError):
        LogisticModel().predict_proba(np.zeros((2,len(FEATURES))))

def test_corrupted_model_rejected(tmp_path):
    X,y=sample()
    m=LogisticModel(epochs=5).fit(X,y)
    path=tmp_path/"model.json"
    m.save(path)
    p=json.loads(path.read_text())
    p["scale"][0]=0
    path.write_text(json.dumps(p))
    with pytest.raises(ValueError):
        LogisticModel.load(path)

def test_model_roundtrip(tmp_path):
    X,y=sample()
    m=LogisticModel(epochs=5).fit(X,y)
    path=tmp_path/"model.json"
    m.save(path)
    np.testing.assert_allclose(m.predict_proba(X),
                               LogisticModel.load(path).predict_proba(X))


def test_labels_accept_configured_barriers():
    import pandas as pd
    from phoenix.features import make_labels

    idx = pd.date_range("2026-01-01", periods=8, freq="15min", tz="UTC")
    df = pd.DataFrame({
        "open": [1.0]*8,
        "high": [1.0, 1.0, 1.04, 1.0, 1.0, 1.0, 1.0, 1.0],
        "low": [1.0]*8,
        "close": [1.0]*8,
        "atr": [0.01]*8
    }, index=idx)

    labels = make_labels(df, horizon=3, reward_atr=3.0, risk_atr=1.5)
    assert labels.iloc[0] == 1.0


def test_failed_training_removes_stale_model(tmp_path, monkeypatch):
    import importlib
    train_module = importlib.import_module("phoenix.train")

    monkeypatch.setattr(train_module, "ROOT", tmp_path)
    model_dir = tmp_path / "models"
    model_dir.mkdir()
    stale = model_dir / "EURUSD.json"
    stale.write_text('{"old": true}')

    monkeypatch.setattr(train_module, "load_pair", lambda *a, **k: object())
    monkeypatch.setattr(train_module, "build_timeframes", lambda x: object())
    monkeypatch.setattr(train_module, "make_features", lambda x: object())

    def fail_training(*args, **kwargs):
        raise ValueError("synthetic training failure")

    monkeypatch.setattr(train_module, "train_pair_model", fail_training)

    with pytest.raises(RuntimeError, match="EURUSD"):
        train_module.train_all({
            "pairs": ["EURUSD"],
            "history_days": 10,
            "download_batch_days": 5
        }, refresh=False)

    assert not stale.exists()
    summary = json.loads(
        (tmp_path / "reports" / "training_summary.json").read_text()
    )
    assert summary["EURUSD"]["status"] == "failed"

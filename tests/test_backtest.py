import numpy as np
import pandas as pd
from pathlib import Path
from unittest.mock import patch

from phoenix.backtest import run_backtest
from phoenix.features import FEATURES


class AlwaysBuyModel:
    def predict_proba(self, X):
        return np.full(len(X), 0.9)


def test_backtest_initializes_daily_balance_and_runs(tmp_path):
    index = pd.date_range(
        "2026-01-05", periods=700, freq="15min", tz="UTC"
    )
    data = pd.DataFrame(index=index)

    for feature in FEATURES:
        data[feature] = 0.1

    data["open"] = 1.1
    data["high"] = 1.101
    data["low"] = 1.099
    data["close"] = 1.1
    data["atr"] = 0.01
    data["h1_trend"] = 1
    data["h4_trend"] = 1

    cfg = {
        "starting_balance": 10000,
        "probability_threshold": 0.62,
        "cost_pips": {"EURUSD": 1.5},
        "max_trades_per_day": 3,
        "max_daily_loss_pct": 0.01,
        "risk_per_trade": 0.0025,
        "stop_atr": 1.5,
        "target_atr": 3.0,
        "max_holding_bars": 4,
        "session_start_utc": 0,
        "session_end_utc": 24,
        "pip_size": {"EURUSD": 0.0001},
    }

    with patch("phoenix.backtest.ROOT", tmp_path):
        metrics = run_backtest(
            "EURUSD", data, AlwaysBuyModel(), cfg
        )

    assert metrics["trades"] > 0
    assert "max_daily_loss_pct" in metrics
    assert np.isfinite(metrics["max_daily_loss_pct"])

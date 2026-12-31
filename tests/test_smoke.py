#!/usr/bin/env python3
"""Offline smoke tests for VIN AI BRAIN / PHOENIX. No network or broker access."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from phoenix.common import clean_ohlc, valid_ohlc
from phoenix.data import to_timeframe
from phoenix.features import FEATURES, make_features
from phoenix.model import LogisticModel
from phoenix.risk import size_lots
from phoenix.backtest import daily_loss_limit_reached
from phoenix.data import build_timeframes


class SmokeTests(unittest.TestCase):
    def test_config_and_pair_files(self):
        cfg = json.loads((ROOT / "config.json").read_text())
        self.assertEqual(cfg["pairs"], ["EURUSD", "USDCAD", "GBPUSD"])
        self.assertEqual(len(set(cfg["pairs"])), 3)
        # Market data is intentionally excluded from Git; when supplied locally,
        # each cached file must be present and non-empty.
        for pair in cfg["pairs"]:
            path = ROOT / "data" / f"{pair}_M1.csv"
            if path.exists():
                self.assertGreater(path.stat().st_size, 0, pair)

    def test_ohlc_cleaning_and_validation(self):
        ix = pd.date_range("2026-01-01", periods=4, freq="min", tz="UTC")
        df = pd.DataFrame({
            "open": [1.0, 1.1, -1, 1.0],
            "high": [1.2, 1.2, 1.1, 0.9],
            "low": [0.9, 1.0, 0.8, 0.8],
            "close": [1.1, 1.1, 1.0, 0.85],
        }, index=ix)
        got = clean_ohlc(df)
        self.assertEqual(len(got), 2)
        self.assertTrue(valid_ohlc(got))

    def test_timeframe_discards_incomplete_bar(self):
        ix = pd.date_range("2026-01-01", periods=12, freq="min", tz="UTC")
        df = pd.DataFrame({"open":1.0,"high":1.1,"low":0.9,"close":1.0}, index=ix)
        out = to_timeframe(df, 5)
        self.assertEqual(len(out), 2)
        self.assertTrue((out.index.minute.isin([5, 10])).all())

    def test_model_roundtrip(self):
        rng = np.random.default_rng(7)
        X = rng.normal(size=(250, len(FEATURES)))
        y = (X[:, 0] - X[:, 1] > 0).astype(float)
        model = LogisticModel(epochs=80).fit(X, y)
        before = model.predict_proba(X[:10])
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "model.json"
            model.save(path)
            after = LogisticModel.load(path).predict_proba(X[:10])
        np.testing.assert_allclose(before, after, rtol=1e-10, atol=1e-10)

    def test_rounded_lot_risk_is_within_budget(self):
        for pair, price, pip in (("EURUSD", 1.10, 0.0001), ("USDJPY", 150.0, 0.01)):
            lots, budget = size_lots(10000.0, 0.005, price, price-0.0015, pair, pip)
            pip_value = 100000.0*pip if pair.endswith("USD") else 100000.0*pip/price
            actual = lots*(abs(price-(price-0.0015))/pip)*pip_value
            self.assertLessEqual(actual, budget + 1e-9)

    def test_real_cached_pipeline_one_pair(self):
        path = ROOT / "data" / "EURUSD_M1.csv"
        if not path.exists():
            self.skipTest("Optional local market-data cache is not committed to Git.")
        m1 = pd.read_csv(path, parse_dates=["timestamp"], index_col="timestamp")
        m1 = clean_ohlc(m1.tail(180000))
        self.assertGreater(len(m1), 10000)
        tfs = build_timeframes(m1)
        base = make_features(tfs)
        self.assertTrue(set(FEATURES).issubset(base.columns))
        usable = base.dropna(subset=FEATURES + ["atr", "h1_trend", "h4_trend"])
        self.assertGreater(len(usable), 100)
        self.assertTrue(np.isfinite(usable[FEATURES].to_numpy()).all())

    def test_daily_loss_limit_uses_daily_opening_equity(self):
        self.assertFalse(daily_loss_limit_reached(-99.0, 10000.0, 0.01))
        self.assertTrue(daily_loss_limit_reached(-100.0, 10000.0, 0.01))
        self.assertFalse(daily_loss_limit_reached(-119.0, 12000.0, 0.01))
        self.assertTrue(daily_loss_limit_reached(-120.0, 12000.0, 0.01))

    def test_daily_loss_limit_rejects_invalid_inputs(self):
        with self.assertRaises(ValueError):
            daily_loss_limit_reached(-100.0, 0.0, 0.01)
        with self.assertRaises(ValueError):
            daily_loss_limit_reached(-100.0, 10000.0, float("nan"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

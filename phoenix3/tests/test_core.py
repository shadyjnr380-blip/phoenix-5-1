import numpy as np
import pandas as pd
import pytest

from phoenix3.features import make_features, FEATURES
from phoenix3.engine import make_labels, _metrics, research, predict_latest, _select_model_tournament_winner, _walk_forward_log_loss, _walk_forward_candidate_score
from phoenix3.validation import purged_partitions, wilson
from phoenix3.train_duka import to_m15


def sample(n=2200):
    rng = np.random.default_rng(7)
    idx = pd.date_range("2025-01-01", periods=n, freq="15min", tz="UTC")
    r = rng.normal(0, 0.0004, n)
    close = 1.1 * np.exp(np.cumsum(r))
    op = np.r_[close[0], close[:-1]]
    wiggle = np.abs(rng.normal(0, 0.0002, n))
    return pd.DataFrame({
        "open": op,
        "high": np.maximum(op, close) + wiggle,
        "low": np.minimum(op, close) - wiggle,
        "close": close,
        "volume": rng.integers(10, 1000, n)
    }, index=idx)



def sample_m1(m15):
    start=m15.index[0]-pd.Timedelta(minutes=15)
    idx=pd.date_range(start=start,periods=len(m15)*15,freq="min")
    rng=np.random.default_rng(81)
    close=1.1*np.exp(np.cumsum(rng.normal(0,0.00003,len(idx))))
    op=np.r_[close[0],close[:-1]]
    wiggle=np.full(len(idx),0.00002)
    return pd.DataFrame({
        "open":op,"high":np.maximum(op,close)+wiggle,
        "low":np.minimum(op,close)-wiggle,"close":close,
        "volume":rng.integers(5,100,len(idx))
    },index=idx)

def test_features_are_finite_after_warmup():
    candles=sample()
    f = make_features(candles,execution_m1=sample_m1(candles))
    assert set(FEATURES).issubset(f.columns)
    assert f.dropna().shape[0] > 1000
    assert f["m1_tick_volume_available"].iloc[-1] == 1


def test_features_do_not_repaint_past_rows():
    candles = sample()
    before = make_features(candles)
    changed = candles.copy()
    changed.iloc[-1, changed.columns.get_loc("high")] *= 1.03
    changed.iloc[-1, changed.columns.get_loc("low")] *= .97
    changed.iloc[-1, changed.columns.get_loc("close")] *= 1.02
    after = make_features(changed)
    pd.testing.assert_series_equal(before.iloc[-20], after.iloc[-20], check_names=False)


def test_labels_enter_next_candle_open_and_settle_expiry_close():
    idx = pd.date_range("2026-01-01", periods=4, freq="15min", tz="UTC")
    candles = pd.DataFrame({
        "open":  [1.0, 2.0, 1.0, 1.0],
        "high":  [1.1, 2.1, 1.3, 1.1],
        "low":   [.9, 1.7, .9, .9],
        "close": [1.0, 1.8, 1.2, 1.0],
    }, index=idx)
    labels, returns = make_labels(candles, expiry_bars=1, neutral_move=0.0)
    # Row 0 enters at 2.0 (next open), not 1.0 (signal candle close).
    assert returns.iloc[0] == pytest.approx(1.8 / 2.0 - 1.0)
    assert labels.iloc[0] == -1
    assert labels.iloc[1] == 1
    assert labels.iloc[2] == 0
    assert np.isnan(labels.iloc[3])


def test_expiry_uses_requested_future_candle_close():
    idx = pd.date_range("2026-01-01", periods=5, freq="15min", tz="UTC")
    candles = pd.DataFrame({
        "open": [1.0, 2.0, 3.0, 1.0, 1.0],
        "high": [1.1, 2.1, 3.4, 1.1, 1.1],
        "low": [.9, 1.9, 2.9, .9, .9],
        "close": [1.0, 2.0, 3.3, 1.0, 1.0],
    }, index=idx)
    labels, returns = make_labels(candles, expiry_bars=2, neutral_move=0.0)
    # Signal on row 0: entry at row 1 open (2.0), expiry at row 2 close (3.3).
    assert returns.iloc[0] == pytest.approx(3.3 / 2.0 - 1.0)
    assert labels.iloc[0] == 1


def test_labels_discard_missing_candle_gap():
    idx = pd.to_datetime([
        "2026-01-01T00:00:00Z",
        "2026-01-01T00:15:00Z",
        "2026-01-01T00:45:00Z",
        "2026-01-01T01:00:00Z",
    ])
    candles = pd.DataFrame({
        "open": [1.0, 1.0, 1.0, 1.0],
        "high": [1.1, 1.1, 1.1, 1.1],
        "low": [.9, .9, .9, .9],
        "close": [1.0, 1.1, 1.1, 1.1],
    }, index=idx)
    labels, returns = make_labels(candles, expiry_bars=1, neutral_move=0.0)
    assert np.isnan(labels.iloc[1])
    assert np.isnan(returns.iloc[1])


def test_metrics_use_binary_trade_direction_and_ties_as_zero_pnl():
    actual_returns = np.array([.01, -.01, -.02, 0.0])
    y = np.array([1, -1, 0, -1])
    probs = np.tile([.1, .1, .8], (4, 1))
    chosen = np.ones(4, dtype=int)
    metrics = _metrics(actual_returns, y, probs, chosen, payout=.80)
    assert metrics["wins"] == 1
    assert metrics["losses"] == 2
    assert metrics["ties"] == 1
    assert metrics["net_profit_stakes"] == pytest.approx(-1.2)
    assert metrics["expectancy_per_stake"] == pytest.approx(-.3)
    assert metrics["longest_losing_streak"] == 2


def test_purged_partitions_lock_newest_calendar_month():
    idx = pd.date_range("2025-01-01", periods=6000, freq="15min", tz="UTC")
    p = purged_partitions(6000, 8, idx)
    assert p["train"][-1] < p["calibration"][0]
    assert p["calibration"][-1] < p["selection"][0]
    assert p["selection"][-1] < p["test"][0]
    assert all(idx[i].year == idx[-1].year and idx[i].month == idx[-1].month for i in p["test"])
    assert all(idx[i].month != idx[-1].month or idx[i].year != idx[-1].year for k in ("train", "calibration", "selection") for i in p[k])


def test_wilson_interval():
    lo, hi = wilson(80, 100)
    assert lo < .8 < hi

def test_zero_qualified_signals_report_undefined_trade_metrics_not_zero_accuracy():
    returns = np.array([.01, -.01, .02])
    labels = np.array([1, -1, 1])
    probs = np.tile([.1, .1, .8], (3, 1))
    decisions = np.zeros(3, dtype=int)
    metrics = _metrics(returns, labels, probs, decisions, payout=.80)
    assert metrics["signals"] == 0
    assert metrics["coverage_pct"] == 0
    assert metrics["accuracy_pct_excluding_ties"] is None
    assert metrics["accuracy_wilson_95_pct_excluding_ties"] == [None, None]
    assert metrics["expectancy_per_stake"] is None
    assert metrics["net_profit_stakes"] == 0.0


def test_validation_classification_report_zero_signals_is_undefined():
    from phoenix3.validation import classification_report
    report = classification_report(
        np.array([1, -1]), np.array([0, 0]),
        np.array([[.1, .1, .8], [.8, .1, .1]]), payout=.80
    )
    assert report["signals"] == 0
    assert report["accuracy_pct"] is None
    assert report["accuracy_wilson_95_pct"] == [None, None]
    assert report["payout_adjusted_expectancy_per_stake"] is None



def test_m15_aggregation_does_not_fabricate_missing_volume():
    idx = pd.date_range("2026-01-01", periods=30, freq="min", tz="UTC")
    m1 = pd.DataFrame({
        "open": np.ones(30), "high": np.ones(30) * 1.01,
        "low": np.ones(30) * .99, "close": np.ones(30),
        "volume": np.nan
    }, index=idx)
    m15 = to_m15(m1)
    assert len(m15) == 2
    assert m15["volume"].isna().all()


def test_research_rejects_unsupported_cross_pair():
    with pytest.raises(ValueError, match="Unsupported pair"):
        research("EURGBP", sample(), payout=0.8)


def test_two_major_pairs_are_supported_by_research_engine():
    from phoenix3.engine import SUPPORTED_PAIRS
    from phoenix3.train_duka import INSTRUMENTS
    assert SUPPORTED_PAIRS == ("EURUSD", "GBPUSD")
    assert set(SUPPORTED_PAIRS) == set(INSTRUMENTS)
    assert INSTRUMENTS["GBPUSD"] == "INSTRUMENT_FX_MAJORS_GBP_USD"
    assert "USDJPY" not in INSTRUMENTS
    with pytest.raises(ValueError, match="Unsupported pair"):
        research("USDJPY", sample(), payout=0.8)


def test_research_rejects_non_15_minute_expiry():
    with pytest.raises(ValueError, match="15 minutes"):
        research("EURUSD", sample(), payout=0.8, expiry_bars=2)


def test_predictor_rejects_unsupported_cross_pair(tmp_path):
    with pytest.raises(ValueError, match="Unsupported pair"):
        predict_latest("EURGBP", sample(), model_dir=tmp_path)

    
def test_m15_validator_rejects_non_finite_or_impossible_ohlc():
    from phoenix3.engine import make_labels
    candles = sample(2200)
    corrupt = candles.copy()
    corrupt.iloc[100, corrupt.columns.get_loc("close")] = np.nan
    with pytest.raises(ValueError, match="finite and positive"):
        make_labels(corrupt, expiry_bars=1, neutral_move=0.0)

    impossible = candles.copy()
    impossible.iloc[100, impossible.columns.get_loc("high")] = (
        impossible.iloc[100]["low"] - 0.01
    )
    with pytest.raises(ValueError, match="high is below"):
        make_labels(impossible, expiry_bars=1, neutral_move=0.0)


def test_engine_rejects_non_m15_candle_spacing():
    candles = sample(2200)
    candles.index = pd.date_range("2025-01-01", periods=len(candles), freq="5min", tz="UTC")
    with pytest.raises(ValueError, match="15-minute candles"):
        make_labels(candles, expiry_bars=1, neutral_move=0.0)


def test_m15_aggregation_rejects_non_minute_aligned_input():
    idx = pd.date_range("2026-01-01T00:00:30Z", periods=30, freq="min")
    m1 = pd.DataFrame({
        "open": np.ones(30), "high": np.ones(30) * 1.01,
        "low": np.ones(30) * .99, "close": np.ones(30),
        "volume": np.nan
    }, index=idx)
    with pytest.raises(ValueError, match="exact minute boundaries"):
        to_m15(m1)

    
def test_model_artifact_hash_detects_corruption(tmp_path):
    from phoenix3.engine import _artifact_sha256, _verify_artifact
    artifact = tmp_path / "model.joblib"
    artifact.write_bytes(b"model-v1")
    digest = _artifact_sha256(artifact)
    _verify_artifact(artifact, digest)
    artifact.write_bytes(b"corrupted-model")
    with pytest.raises(ValueError, match="integrity check failed"):
        _verify_artifact(artifact, digest)


def test_model_artifact_hash_fails_closed_when_missing(tmp_path):
    from phoenix3.engine import _verify_artifact
    artifact = tmp_path / "model.joblib"
    artifact.write_bytes(b"model")
    with pytest.raises(ValueError, match="integrity check failed"):
        _verify_artifact(artifact, None)


def test_payout_sensitivity_uses_same_signals_and_monotonic_payoff():
    from phoenix3.benchmarks import payout_sensitivity
    returns = np.array([.01, -.01, .0, .02, -.02])
    decisions = np.array([1, -1, 1, 1, -1])
    results = payout_sensitivity(returns, decisions)
    evs = [results[k]["expectancy_per_stake"] for k in sorted(results)]
    assert evs == sorted(evs)
    assert all(results[k]["signals"] == 5 for k in results)


def test_frequency_matched_random_baseline_is_reproducible():
    from phoenix3.benchmarks import frequency_matched_random
    returns = np.linspace(-.01, .01, 100)
    decisions = np.zeros(100, dtype=int)
    decisions[:8] = 1
    decisions[8:13] = -1
    a = frequency_matched_random(returns, decisions, .5, simulations=100, seed=7)
    b = frequency_matched_random(returns, decisions, .5, simulations=100, seed=7)
    assert a == b
    assert a["signals_matched"] == 13
    assert a["buy_signals_matched"] == 8
    assert a["sell_signals_matched"] == 5


def test_momentum_baseline_threshold_is_selected_only_on_development_data():
    from phoenix3.benchmarks import momentum_baseline
    x = np.linspace(-.02, .02, 100)
    returns = x * .5
    report = momentum_baseline(x, returns, x, returns, .5)
    assert report["selection"] is not None
    assert "locked_month_test" in report

    
def test_metrics_include_log_loss_and_calibration_diagnostics():
    returns = np.array([.01, -.01, 0.0])
    labels = np.array([1, -1, 0])
    probs = np.array([[.05, .05, .90], [.90, .05, .05], [.1, .8, .1]])
    decisions = np.array([1, -1, 0])
    metrics = _metrics(returns, labels, probs, decisions, .5)
    assert metrics["log_loss"] > 0
    assert 0 <= metrics["expected_calibration_error_10bin"] <= 1
    assert isinstance(metrics["calibration_bins"], list)


def test_biquote_parser_keeps_only_closed_non_backfilled_mid_bars():
    from phoenix3.biquote_collector import parse_biquote_m15, FEED_ID
    payload = {
        "symbol": "EURUSD", "interval": "15m",
        "bars": [
            {"openTime":"2026-12-31T10:00:00Z","open":1.1,"high":1.2,"low":1.0,"close":1.15,"tickVolume":120,"isOpen":False},
            {"openTime":"2026-12-31T10:15:00Z","open":1.1,"high":1.2,"low":1.0,"close":1.15,"tickVolume":120,"isOpen":True},
            {"openTime":"2026-12-31T09:45:00Z","open":1.1,"high":1.2,"low":1.0,"close":1.15,"tickVolume":120,"backfilled":True},
        ]
    }
    frame = parse_biquote_m15(payload)
    assert len(frame) == 1
    assert frame.index[0] == pd.Timestamp("2026-12-31T10:15:00Z")
    assert frame.iloc[0]["volume"] == 120
    assert FEED_ID == "BIQUOTE_MID_V1"


def test_biquote_parser_rejects_wrong_pair_or_timeframe():
    from phoenix3.biquote_collector import parse_biquote_m15
    with pytest.raises(ValueError, match="EURUSD / 15m"):
        parse_biquote_m15({"symbol":"GBPUSD","interval":"15m","bars":[]})


def test_biquote_collector_storage_is_idempotent(tmp_path):
    from phoenix3.biquote_collector import BiquoteM15Collector, parse_biquote_m15
    payload = {
        "symbol":"EURUSD","interval":"15m",
        "bars":[{"openTime":"2026-12-31T10:00:00Z","open":1.1,"high":1.2,"low":1.0,"close":1.15,"tickVolume":120,"isOpen":False}]
    }
    frame = parse_biquote_m15(payload)
    store = BiquoteM15Collector(tmp_path / "feed.sqlite3")
    assert store.store(frame) == 1
    assert store.store(frame) == 0
    loaded = store.load()
    assert len(loaded) == 1
    assert loaded.index[0] == pd.Timestamp("2026-12-31T10:15:00Z")


def test_predictor_rejects_stale_feature_schema(tmp_path):
    import json
    from phoenix3.engine import predict_latest
    report = {
        "pair":"EURUSD","expiry_bars":1,"entry_lead_seconds":60,
        "expiry_minutes":15,"feed_type":"BIQUOTE_MID_V1","features":["ret1","ret2"]
    }
    (tmp_path / "EURUSD_report.json").write_text(json.dumps(report))
    with pytest.raises(ValueError, match="feature schema mismatch"):
        predict_latest(
            "EURUSD", sample(), model_dir=tmp_path,
            expected_feed_type="BIQUOTE_MID_V1", execution_m1=sample_m1(sample())
        )


def test_predictor_rejects_model_feed_mismatch(tmp_path):
    from phoenix3.engine import predict_latest
    report = {"pair":"EURUSD","expiry_bars":1,"entry_lead_seconds":60,"expiry_minutes":15,"feed_type":"DUKASCOPY_BID"}
    (tmp_path / "EURUSD_report.json").write_text(__import__("json").dumps(report))
    with pytest.raises(ValueError, match="feed identity mismatch"):
        predict_latest("EURUSD", sample(), model_dir=tmp_path, expected_feed_type="BIQUOTE_MID_V1")


def test_biquote_collector_marks_fresh_data_healthy(tmp_path):
    import asyncio
    import httpx
    from phoenix3.biquote_collector import BiquoteM15Collector
    payloads = {
        "15m": {"symbol":"EURUSD","interval":"15m","bars":[
            {"openTime":"2026-12-31T10:00:00Z","open":1.1,"high":1.2,"low":1.0,"close":1.15,"tickVolume":120,"isOpen":False}
        ]},
        "1m": {"symbol":"EURUSD","interval":"1m","bars":[
            {"openTime":"2026-12-31T10:14:00Z","open":1.1,"high":1.2,"low":1.0,"close":1.15,"tickVolume":12,"isOpen":False}
        ]}
    }
    async def handler(request):
        return httpx.Response(200, json=payloads[request.url.params["interval"]])
    async def run():
        collector = BiquoteM15Collector(tmp_path / "feed.sqlite3")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await collector.collect_once(client, now=pd.Timestamp("2026-12-31T10:16:00Z").to_pydatetime())
    result = asyncio.run(run())
    assert result["status"] == "healthy"
    assert result["m15_received"] == 1
    assert result["m15_inserted"] == 1
    assert result["m1_received"] == 1
    assert result["m1_inserted"] == 1


def test_scheduled_labels_use_exact_60_second_entry_and_15_minute_expiry():
    from phoenix3.engine import make_scheduled_labels
    m15_index = pd.date_range("2026-01-01T10:15:00Z", periods=3, freq="15min")
    m15 = pd.DataFrame({
        "open":[1.0,2.0,2.0], "high":[2.1,2.1,2.1],
        "low":[.9,1.9,1.9], "close":[2.0,2.0,2.0]
    }, index=m15_index)
    m1_index = pd.date_range("2026-01-01T10:16:00Z", periods=30, freq="min")
    m1 = pd.DataFrame({
        "open":np.ones(30), "high":np.ones(30)*1.2,
        "low":np.ones(30)*.9, "close":np.ones(30)*1.01
    }, index=m1_index)
    m1.loc[pd.Timestamp("2026-01-01T10:30:00Z"), "close"] = 1.10
    labels, returns = make_scheduled_labels(m15, m1)
    assert returns.iloc[0] == pytest.approx(1.10 / 1.0 - 1.0)
    assert labels.iloc[0] == 1


def test_scheduled_labels_discard_missing_m1_execution_bar():
    from phoenix3.engine import make_scheduled_labels
    m15_index = pd.date_range("2026-01-01T10:15:00Z", periods=3, freq="15min")
    m15 = pd.DataFrame({
        "open":[1.0]*3, "high":[1.1]*3, "low":[.9]*3, "close":[1.0]*3
    }, index=m15_index)
    m1_index = pd.date_range("2026-01-01T10:16:00Z", periods=30, freq="min").delete(5)
    m1 = pd.DataFrame({
        "open":[1.0]*len(m1_index), "high":[1.1]*len(m1_index),
        "low":[.9]*len(m1_index), "close":[1.01]*len(m1_index)
    }, index=m1_index)
    labels, returns = make_scheduled_labels(m15, m1)
    assert np.isnan(labels.iloc[0])
    assert np.isnan(returns.iloc[0])


def test_scheduled_labels_reject_different_timing_contract():
    from phoenix3.engine import make_scheduled_labels
    m15 = sample(2200)
    m1_index = pd.date_range("2025-01-01", periods=33000, freq="min", tz="UTC")
    m1 = pd.DataFrame({
        "open":np.ones(len(m1_index)), "high":np.ones(len(m1_index))*1.1,
        "low":np.ones(len(m1_index))*.9, "close":np.ones(len(m1_index))
    }, index=m1_index)
    with pytest.raises(ValueError, match="fixed to 60-second"):
        make_scheduled_labels(m15, m1, entry_lead_seconds=30)


def test_biquote_m1_parser_preserves_bar_open_time():
    from phoenix3.biquote_collector import parse_biquote_m1
    payload = {
        "symbol":"EURUSD","interval":"1m",
        "bars":[
            {"openTime":"2026-12-31T10:14:00Z","open":1.1,"high":1.2,"low":1.0,"close":1.15,"tickVolume":12,"isOpen":False},
            {"openTime":"2026-12-31T10:15:00Z","open":1.1,"high":1.2,"low":1.0,"close":1.15,"tickVolume":12,"isOpen":True},
            {"openTime":"2026-12-31T10:13:00Z","open":1.1,"high":1.2,"low":1.0,"close":1.15,"tickVolume":12,"backfilled":True}
        ]
    }
    frame = parse_biquote_m1(payload)
    assert len(frame) == 1
    assert frame.index[0] == pd.Timestamp("2026-12-31T10:14:00Z")


def test_biquote_collector_stores_m1_execution_bars_idempotently(tmp_path):
    from phoenix3.biquote_collector import BiquoteM15Collector, parse_biquote_m1
    payload = {"symbol":"EURUSD","interval":"1m","bars":[
        {"openTime":"2026-12-31T10:14:00Z","open":1.1,"high":1.2,"low":1.0,"close":1.15,"tickVolume":12,"isOpen":False}
    ]}
    frame = parse_biquote_m1(payload)
    store = BiquoteM15Collector(tmp_path / "feed.sqlite3")
    assert store.store_m1(frame) == 1
    assert store.store_m1(frame) == 0
    loaded = store.load_m1()
    assert len(loaded) == 1
    assert loaded.index[0] == pd.Timestamp("2026-12-31T10:14:00Z")


def test_scheduled_label_validators_reject_off_grid_timestamps():
    from phoenix3.engine import make_scheduled_labels
    m15 = sample(2200)
    m15.index = m15.index + pd.Timedelta(seconds=30)
    m1_index = pd.date_range("2025-01-01", periods=33000, freq="min", tz="UTC")
    m1 = pd.DataFrame({
        "open":np.ones(len(m1_index)), "high":np.ones(len(m1_index))*1.1,
        "low":np.ones(len(m1_index))*.9, "close":np.ones(len(m1_index))
    }, index=m1_index)
    with pytest.raises(ValueError, match="15-minute boundaries"):
        make_scheduled_labels(m15, m1)


def test_predictor_rejects_old_label_schedule_artifacts(tmp_path):
    from phoenix3.engine import predict_latest
    report = {"pair":"EURUSD","expiry_bars":1,"entry_lead_seconds":30,"expiry_minutes":15,"features":FEATURES,"feed_type":"DUKASCOPY_BID"}
    (tmp_path / "EURUSD_report.json").write_text(__import__("json").dumps(report))
    with pytest.raises(ValueError, match="60-second entry"):
        predict_latest("EURUSD", sample(), model_dir=tmp_path, expected_feed_type="DUKASCOPY_BID")

def test_research_training_entrypoint_accepts_scheduled_execution_data_and_reports_regimes(tmp_path, monkeypatch):
    import phoenix3.engine as engine
    import phoenix3.features as feature_module

    candles = sample(300)
    m1_index = pd.date_range(candles.index[0] + pd.Timedelta(minutes=1),
                             candles.index[-1] + pd.Timedelta(minutes=15), freq="min")
    execution_m1 = pd.DataFrame({
        "open": np.ones(len(m1_index)),
        "high": np.ones(len(m1_index)) * 1.02,
        "low": np.ones(len(m1_index)) * .99,
        "close": np.ones(len(m1_index)) * 1.01,
    }, index=m1_index)

    feature_frame = pd.DataFrame(
        {name: np.zeros(len(candles), dtype=float) for name in FEATURES},
        index=candles.index,
    )
    feature_frame["realized_vol"] = np.linspace(.001, .003, len(candles))
    feature_frame["ret8"] = np.linspace(-.002, .002, len(candles))
    monkeypatch.setattr(feature_module, "make_features", lambda *_args, **_kwargs: feature_frame.copy())
    monkeypatch.setattr(engine, "purged_partitions", lambda n, horizon, timestamps: {
        "train": np.arange(0, 100),
        "calibration": np.arange(100, 160),
        "selection": np.arange(160, 230),
        "test": np.arange(230, 300),
    })

    class ConstantModel:
        def fit(self, x, y):
            self.classes_ = np.array([-1, 0, 1])
            return self
        def predict_proba(self, x):
            return np.tile([.1, .1, .8], (len(x), 1))

    monkeypatch.setattr(engine, "_models", lambda: {
        "test_a": ConstantModel(), "test_b": ConstantModel(), "test_c": ConstantModel()
    })
    monkeypatch.setattr(engine, "dump", lambda model, path: None)
    monkeypatch.setattr(engine, "_artifact_sha256", lambda path: "test-hash")

    report = engine.research(
        "EURUSD", candles, payout=.50, output_dir=tmp_path,
        feed_type="UNIT_TEST_FEED", execution_m1=execution_m1,
        entry_lead_seconds=60, expiry_minutes=15,
    )
    assert report["entry_lead_seconds"] == 60
    assert report["expiry_minutes"] == 15
    assert set(report["regime_metrics"]) == {"low", "medium", "high"}
    assert set(report["trend_regime_metrics"]) == {"low_trend", "medium_trend", "high_trend"}
    assert sum(item["rows"] for item in report["trend_regime_metrics"].values()) == 70
    assert "descriptive locked-test diagnostics only" in report["regime_diagnostics_note"]
    assert sum(item["rows"] for item in report["market_regime_diagnostics"].values()) == 70
    assert all(item["descriptive_only"] for item in report["market_regime_diagnostics"].values())
    assert sum(item["rows"] for item in report["time_of_day_metrics"].values()) == 70
    assert report["forced_direction_random_baseline"]["signals_matched"] == 70
    # Constant model probabilities cannot support a reliable empirical
    # confidence mapping; the qualified policy must fail closed rather than
    # manufacture confidence from an unvarying score.
    assert report["directional_confidence_calibration"]["enabled"] is False
    assert report["test"]["signals"] == 0

def test_training_cli_help_handles_percent_sign():
    import subprocess
    import sys
    result = subprocess.run(
        [sys.executable, "-m", "phoenix3.train_duka", "--help"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "50%" in result.stdout

def test_m1_microstructure_features_are_causal_and_gap_aware():
    candles=sample(100)
    m1=sample_m1(candles)
    before=make_features(candles,execution_m1=m1)
    changed=m1.copy()
    changed.iloc[-5:,changed.columns.get_loc("close")]*=1.02
    changed.iloc[-5:,changed.columns.get_loc("high")]*=1.02
    after=make_features(candles,execution_m1=changed)
    pd.testing.assert_series_equal(before.iloc[-10],after.iloc[-10],check_names=False)
    broken=m1.drop(m1.index[-2])
    gap=make_features(candles,execution_m1=broken)
    assert np.isnan(gap["m1_ret_15"].iloc[-1])


def test_predict_latest_requires_m1_for_microstructure_features(tmp_path):
    import json
    report={"pair":"EURUSD","expiry_bars":1,"entry_lead_seconds":60,
            "expiry_minutes":15,"features":FEATURES,"feed_type":"DUKASCOPY_BID"}
    (tmp_path/"EURUSD_report.json").write_text(json.dumps(report))
    with pytest.raises(ValueError,match="M1 execution candles are required"):
        predict_latest("EURUSD",sample(),model_dir=tmp_path,
                       expected_feed_type="DUKASCOPY_BID")

def test_extended_indicator_and_candlestick_features_are_present_and_causal():
    candles = sample(260)
    f = make_features(candles)
    expected = {
        "rsi_slope_3", "rsi_cross_up_30", "rsi_overbought", "adx_14",
        "plus_di_14", "minus_di_14", "stoch_k_14", "bb_percent_b",
        "williams_r_14", "donchian_position_20",
        "candle_doji", "candle_bullish_engulfing", "candle_bearish_engulfing",
        "candle_hammer_shape", "candle_morning_star", "candle_evening_star",
        "candle_three_white_soldiers", "candle_three_black_crows",
        "candle_inside_bar", "candle_outside_bar", "candle_tweezer_top",
        "candle_tweezer_bottom"
    }
    assert expected.issubset(f.columns)
    assert set(FEATURES).issubset(f.columns)
    assert f.iloc[-1].notna().all()
    changed = candles.copy()
    changed.iloc[-1, changed.columns.get_loc("close")] *= 1.0001
    changed.iloc[-1, changed.columns.get_loc("high")] = max(
        changed.iloc[-1]["high"], changed.iloc[-1]["open"], changed.iloc[-1]["close"]
    ) + 1e-8
    changed_features = make_features(changed)
    pd.testing.assert_series_equal(f.iloc[-2], changed_features.iloc[-2], check_names=False)


def test_market_regime_and_structure_features_are_causal_and_present():
    candles = sample(320)
    before = make_features(candles)
    expected = {
        "regime_trend_efficiency_20", "regime_volatility_ratio_20",
        "regime_directional_bias", "regime_trend_strength",
        "regime_range_compression", "structure_distance_prior_high_20_atr",
        "structure_distance_prior_low_20_atr", "structure_break_up_20",
        "structure_break_down_20", "structure_break_up_50",
        "structure_break_down_50", "structure_sweep_high_20",
        "structure_sweep_low_20", "candle_hammer_context",
        "candle_hanging_man_context", "candle_inverted_hammer_context",
        "candle_shooting_star_context"
    }
    assert expected.issubset(before.columns)
    assert expected.issubset(set(FEATURES))
    changed = candles.copy()
    changed.iloc[-1, changed.columns.get_loc("high")] *= 1.01
    changed.iloc[-1, changed.columns.get_loc("close")] *= 1.001
    changed.iloc[-1, changed.columns.get_loc("low")] = min(
        changed.iloc[-1]["low"], changed.iloc[-1]["open"], changed.iloc[-1]["close"]
    ) - 1e-8
    after = make_features(changed)
    pd.testing.assert_series_equal(before.iloc[-2], after.iloc[-2], check_names=False)
    assert before["structure_break_up_20"].dropna().isin([0.0, 1.0]).all()
    assert before["structure_sweep_low_20"].dropna().isin([0.0, 1.0]).all()



def test_specialist_feature_groups_cover_independent_signal_families():
    from phoenix3.engine import _specialist_feature_groups
    names = [
        "ret1", "ema_gap_8_21", "momentum", "adx_14",
        "candle_doji", "candle_bullish_engulfing",
        "candle_hammer", "candle_bearish_engulfing",
        "structure_break_up_20", "structure_break_down_20",
        "structure_sweep_high_20", "donchian_position_20",
        "rsi", "stoch_k_14", "macd_atr", "bb_width",
        "hour_sin"
    ]
    groups = _specialist_feature_groups(names)
    assert set(groups) == {
        "trend_momentum", "candlestick_patterns",
        "market_structure", "oscillators_volatility"
    }
    assert all(len(columns) >= 4 for columns in groups.values())
    assert "hour_sin" not in sum(groups.values(), [])


def test_specialist_tournament_reports_selection_and_locked_test_without_deploying():
    from phoenix3.engine import _specialist_tournament
    rng = np.random.default_rng(19)
    n = 360
    data = pd.DataFrame({
        "ret1": rng.normal(size=n), "ret8": rng.normal(size=n),
        "ema_gap_8_21": rng.normal(size=n), "momentum": rng.normal(size=n),
        "adx_14": rng.random(n), "regime_trend_strength": rng.random(n),
        "candle_doji": rng.integers(0, 2, n), "candle_hammer_shape": rng.integers(0, 2, n),
        "candle_bullish_engulfing": rng.integers(0, 2, n), "candle_bearish_engulfing": rng.integers(0, 2, n),
        "structure_break_up_20": rng.integers(0, 2, n), "structure_break_down_20": rng.integers(0, 2, n),
        "structure_sweep_high_20": rng.integers(0, 2, n), "structure_sweep_low_20": rng.integers(0, 2, n),
        "rsi": rng.random(n), "stoch_k_14": rng.random(n), "macd_atr": rng.normal(size=n),
        "bb_width": rng.random(n), "williams_r_14": rng.random(n)
    })
    y = rng.choice([-1, 0, 1], size=n)
    returns = rng.normal(0, .001, size=n)
    result = _specialist_tournament(
        data, y, returns, np.arange(0, 180), np.arange(180, 240),
        np.arange(240, 300), np.arange(300, 360), .8
    )
    assert result["selection_partition_only_for_challenger_review"] is True
    assert set(result["specialists"]) == {
        "trend_momentum", "candlestick_patterns",
        "market_structure", "oscillators_volatility"
    }
    for specialist in result["specialists"].values():
        assert specialist["selection"]["rows"] == 60
        assert specialist["locked_test"]["rows"] == 60
        assert specialist["test_used_for_specialist_or_threshold_selection"] is False
        assert 0 <= specialist["locked_test"]["brier_score"] <= 2
        assert "directional_accuracy_pct_excluding_neutral" in specialist["locked_test"]
        assert "directional_coverage_pct" in specialist["locked_test"]



def test_predict_latest_selects_sell_when_buy_fails_and_sell_passes(tmp_path, monkeypatch):
    import json
    import joblib
    import phoenix3.engine as engine
    import phoenix3.features as feature_module
    candles = sample(260)
    m1_index = pd.date_range(candles.index[-1] - pd.Timedelta(minutes=30),
                             candles.index[-1] + pd.Timedelta(minutes=15), freq="min")
    m1 = pd.DataFrame({
        "open": np.ones(len(m1_index)), "high": np.ones(len(m1_index))*1.01,
        "low": np.ones(len(m1_index))*.99, "close": np.ones(len(m1_index))
    }, index=m1_index)
    class VoteModel:
        def __init__(self, probs): self.probs=np.asarray(probs); self.classes_=np.array([-1,0,1])
        def predict_proba(self, x): return np.tile(self.probs, (len(x),1))
    names=["one","two","three"]
    models={name:VoteModel([.1,.1,.8] if i<2 else [.8,.1,.1])
            for i,name in enumerate(names)}
    hashes={}
    for name in names:
        path=tmp_path/f"EURUSD_{name}.joblib"
        path.write_bytes(b"test-model")
        hashes[name]=engine._artifact_sha256(path)
    maps={name:{str(k):{"x":[0.0,1.0],"y":[0.0,1.0]} for k in range(3)} for name in names}
    report={"pair":"EURUSD","expiry_bars":1,"entry_lead_seconds":60,"expiry_minutes":15,
            "features":engine.FEATURES,"feed_type":"TEST","ensemble_weights":{"one":1.0,"two":0.0,"three":0.0},
            "artifact_sha256":hashes,"calibration_maps":maps,
            "directional_side_calibrations":{
                "BUY":{"enabled":True,"x":[0.0,1.0],"y":[0.0,1.0]},
                "SELL":{"enabled":True,"x":[0.0,1.0],"y":[0.0,1.0]},
            },
            "qualified_side_validation":{"BUY":{"validated":False},"SELL":{"validated":True}},
            "flex_policy":{"enabled":False},"thresholds":{"BUY":{"threshold":0.95},"SELL":{"threshold":0.05}},
            "market_regime_cutoffs":{"method":"training_partition_tertiles_only","trend_efficiency_low":0.2,"trend_efficiency_high":0.5,"realized_volatility_low":0.1,"realized_volatility_high":0.2}}
    (tmp_path/"EURUSD_report.json").write_text(json.dumps(report))
    monkeypatch.setattr(feature_module, "make_features", lambda *a,**k: pd.DataFrame(
        {name:np.ones(len(candles)) for name in engine.FEATURES},index=candles.index))
    monkeypatch.setattr(engine, "_verify_artifact", lambda *a,**k: None)
    monkeypatch.setattr(joblib, "load", lambda path: models[str(path).rsplit("/",1)[-1].removesuffix(".joblib").split("_",1)[1]])
    import phoenix3.intelligence as intelligence
    monkeypatch.setattr(intelligence, "data_integrity_report", lambda *a,**k: {"healthy":True})
    monkeypatch.setattr(intelligence, "prediction_explanation", lambda *a,**k: {})
    result=engine.predict_latest("EURUSD",candles,model_dir=tmp_path,
                                 expected_feed_type="TEST",execution_m1=m1)
    assert result["directional_forecast"] == "BUY"
    # Zero-weight challengers must not distort the active champion's vote.
    assert result["specialist_votes"] == {"one":"BUY"}
    assert result["consensus_votes"] == {"BUY":1,"SELL":0}
    # BUY's own threshold and locked-test validation fail, while SELL's
    # independent side analysis passes; the engine must choose SELL.
    assert result["side_analysis"]["BUY"]["passed"] is False
    assert result["side_analysis"]["SELL"]["passed"] is True
    assert result["signal"] == "SELL"
    assert result["recommended_signal"] == "SELL"
    assert result["qualified_signal"] == "SELL"


def test_forced_direction_backtest_uses_weighted_ensemble_probabilities():
    from phoenix3.engine import _ensemble_vote_directions

    # Member majority disagrees with the weighted aggregate on the first row.
    ensemble = np.array([[0.40, 0.05, 0.55], [0.45, 0.10, 0.45]])
    members = {
        "a": np.array([[0.70, 0.10, 0.20], [0.30, 0.10, 0.60]]),
        "b": np.array([[0.65, 0.10, 0.25], [0.40, 0.10, 0.50]]),
        "c": np.array([[0.10, 0.10, 0.80], [0.20, 0.10, 0.70]]),
    }
    # The weighted aggregate determines direction; ties resolve consistently to BUY.
    assert _ensemble_vote_directions(members, ensemble).tolist() == [1, 1]


def test_forced_direction_vote_tie_uses_weighted_ensemble_probability():
    from phoenix3.engine import _ensemble_vote_directions

    members = {
        "a": np.array([[0.60, 0.10, 0.30]]),
        "b": np.array([[0.20, 0.10, 0.70]]),
    }
    ensemble = np.array([[0.30, 0.10, 0.60]])
    assert _ensemble_vote_directions(members, ensemble).tolist() == [1]


def test_forced_direction_rejects_misaligned_member_probabilities():
    from phoenix3.engine import _ensemble_vote_directions
    with pytest.raises(ValueError, match="aligned"):
        _ensemble_vote_directions(
            {"a": np.array([[0.1, 0.1, 0.8], [0.2, 0.2, 0.6]])},
            np.array([[0.2, 0.2, 0.6]])
        )


def test_opportunity_cadence_measures_one_signal_per_two_m15_bars():
    from phoenix3.engine import _opportunity_cadence
    result = _opportunity_cadence(np.array([1, 0, 0, -1, 0, 0]), window_bars=2)
    assert result["complete_windows"] == 3
    assert result["windows_with_at_least_one_signal"] == 2
    assert result["window_coverage_pct"] == pytest.approx(200 / 3)
    assert result["signals"] == 2
    assert result["guaranteed"] is False


def test_opportunity_cadence_rejects_invalid_window():
    from phoenix3.engine import _opportunity_cadence
    with pytest.raises(ValueError, match="positive window size"):
        _opportunity_cadence(np.array([1, 0]), window_bars=0)

def test_metrics_validate_inputs_and_report_payout_break_even():
    returns = np.array([.01, -.01, 0.0])
    labels = np.array([1, -1, 0])
    probs = np.array([[.05, .05, .90], [.90, .05, .05], [.1, .8, .1]])
    decisions = np.array([1, -1, 0])
    metrics = _metrics(returns, labels, probs, decisions, payout=.50)
    assert metrics["break_even_win_rate_pct"] == pytest.approx(100 / 1.5)
    with pytest.raises(ValueError, match="payout"):
        _metrics(returns, labels, probs, decisions, payout=0)
    with pytest.raises(ValueError, match="N x 3"):
        _metrics(returns, labels, probs[:, :2], decisions, payout=.50)
    with pytest.raises(ValueError, match="positive sum"):
        _metrics(returns, labels, np.zeros((3, 3)), decisions, payout=.50)


def test_metrics_reject_fractional_classes_instead_of_truncating():
    returns = np.array([0.01, -0.01])
    probs = np.array([[0.1, 0.1, 0.8], [0.8, 0.1, 0.1]])
    with pytest.raises(ValueError, match="exact integer classes"):
        _metrics(returns, np.array([1.0, -0.4]), probs, np.array([1, -1]), 0.8)
    with pytest.raises(ValueError, match="exact integer classes"):
        _metrics(returns, np.array([1, -1]), probs, np.array([1.2, -1]), 0.8)


def test_metrics_reject_non_numeric_payout_cleanly():
    returns = np.array([0.01])
    labels = np.array([1])
    probs = np.array([[0.1, 0.1, 0.8]])
    with pytest.raises(ValueError, match="payout must be a finite"):
        _metrics(returns, labels, probs, np.array([1]), "unknown")


def test_benchmark_rejects_fractional_or_unknown_decisions():
    from phoenix3.benchmarks import trade_summary
    returns = np.array([0.01, -0.01])
    with pytest.raises(ValueError, match="exact SELL"):
        trade_summary(returns, np.array([1.5, -1]), 0.8)
    with pytest.raises(ValueError, match="exact SELL"):
        trade_summary(returns, np.array([2, -1]), 0.8)


def test_benchmark_rejects_invalid_payout_and_mismatched_arrays():
    from phoenix3.benchmarks import trade_summary
    with pytest.raises(ValueError, match="payout must be a finite"):
        trade_summary(np.array([0.01]), np.array([1]), "not-a-payout")
    with pytest.raises(ValueError, match="equal length"):
        trade_summary(np.array([0.01, -0.01]), np.array([1]), 0.8)


def test_random_benchmark_rejects_invalid_simulation_count():
    from phoenix3.benchmarks import frequency_matched_random
    with pytest.raises(ValueError, match="positive integer"):
        frequency_matched_random(np.array([0.01, -0.01]), np.array([1, -1]), 0.8, simulations=0)


def test_metrics_reject_probability_rows_that_overflow_normalization():
    returns = np.array([0.01])
    labels = np.array([1])
    probs = np.array([[1e308, 1e308, 1e308]])
    with pytest.raises(ValueError, match="finite positive sum"):
        _metrics(returns, labels, probs, np.array([1]), 0.8)



def test_random_benchmark_uses_deterministic_moving_blocks_and_validates_length():
    from phoenix3.benchmarks import frequency_matched_random
    returns = np.sin(np.arange(120) / 4) * 0.001
    decisions = np.zeros(120, dtype=int)
    decisions[[5, 17, 29, 44, 58, 72, 86, 101]] = [1, -1, 1, -1, 1, -1, 1, -1]
    first = frequency_matched_random(returns, decisions, 0.8, simulations=200,
                                     seed=77, block_length=6)
    second = frequency_matched_random(returns, decisions, 0.8, simulations=200,
                                      seed=77, block_length=6)
    assert first == second
    assert first["resampling"] == "moving_block"
    assert first["block_length"] == 6
    assert first["signals_matched"] == 8
    assert first["buy_signals_matched"] == 4
    assert first["sell_signals_matched"] == 4
    with pytest.raises(ValueError, match="block_length"):
        frequency_matched_random(returns, decisions, 0.8, block_length=0)


def test_biquote_collector_supports_gbpusd_without_cross_pair_contamination(tmp_path):
    from phoenix3.biquote_collector import BiquoteM15Collector, parse_biquote_m15, parse_biquote_m1
    m15_payload = {"symbol":"GBPUSD","interval":"15m","bars":[
        {"openTime":"2026-12-31T10:00:00Z","open":1.2,"high":1.21,"low":1.19,"close":1.205,"tickVolume":90,"isOpen":False}
    ]}
    m1_payload = {"symbol":"GBPUSD","interval":"1m","bars":[
        {"openTime":"2026-12-31T10:14:00Z","open":1.2,"high":1.21,"low":1.19,"close":1.205,"tickVolume":9,"isOpen":False}
    ]}
    db_path = tmp_path / "two-pair.sqlite3"
    gbp = BiquoteM15Collector(db_path, pair="GBPUSD")
    eur = BiquoteM15Collector(db_path, pair="EURUSD")
    assert gbp.store(parse_biquote_m15(m15_payload, "GBPUSD")) == 1
    assert gbp.store_m1(parse_biquote_m1(m1_payload, "GBPUSD")) == 1
    assert len(gbp.load()) == 1
    assert len(gbp.load_m1()) == 1
    assert eur.load().empty
    assert eur.load_m1().empty


def test_biquote_gbpusd_collector_requests_pair_specific_endpoints(tmp_path):
    import asyncio
    import httpx
    from phoenix3.biquote_collector import BiquoteM15Collector
    seen = []
    payloads = {
        "15m": {"symbol":"GBPUSD","interval":"15m","bars":[
            {"openTime":"2026-12-31T10:00:00Z","open":1.2,"high":1.21,"low":1.19,"close":1.205,"tickVolume":90,"isOpen":False}
        ]},
        "1m": {"symbol":"GBPUSD","interval":"1m","bars":[
            {"openTime":"2026-12-31T10:14:00Z","open":1.2,"high":1.21,"low":1.19,"close":1.205,"tickVolume":9,"isOpen":False}
        ]}
    }
    async def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json=payloads[request.url.params["interval"]])
    async def run():
        collector = BiquoteM15Collector(tmp_path / "gbp.sqlite3", pair="GBPUSD")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await collector.collect_once(client, now=pd.Timestamp("2026-12-31T10:16:00Z").to_pydatetime())
    result = asyncio.run(run())
    assert result["status"] == "healthy"
    assert len(seen) == 2
    assert all(path.endswith("/GBPUSD/ohlc") for path in seen)



def test_forced_direction_side_accuracy_reports_buy_sell_samples_and_wilson_intervals():
    from phoenix3.engine import _directional_side_accuracy
    returns = np.array([.01, -.01, .02, -.02, 0.0])
    decisions = np.array([1, 1, -1, -1, 1])
    buy = _directional_side_accuracy(returns, decisions, 1)
    sell = _directional_side_accuracy(returns, decisions, -1)
    assert buy["signals"] == 3
    assert buy["wins"] == 1 and buy["losses"] == 1 and buy["ties"] == 1
    assert buy["accuracy_pct_excluding_ties"] == 50.0
    assert len(buy["wilson_95_pct_excluding_ties"]) == 2
    assert sell["signals"] == 2
    assert sell["wins"] == 1 and sell["losses"] == 1
    assert sell["accuracy_pct_excluding_ties"] == 50.0


def test_locked_test_side_validation_requires_60_percent_and_positive_expectancy():
    import numpy as np
    from phoenix3.engine import _validated_side_metrics

    returns = np.array([0.001] * 70 + [-0.001] * 30)
    y = np.where(returns > 0, 1, -1)
    probabilities = np.tile([0.25, 0.25, 0.50], (100, 1))
    decisions = np.ones(100, dtype=int)
    result = _validated_side_metrics(returns, y, probabilities, decisions, 1, 0.50)
    assert result["validated"] is True
    assert result["validated_win_rate_pct"] == 70.0
    assert result["signals"] == 100


def test_locked_test_side_validation_rejects_sub_60_percent():
    import numpy as np
    from phoenix3.engine import _validated_side_metrics

    returns = np.array([0.001] * 55 + [-0.001] * 45)
    y = np.where(returns > 0, 1, -1)
    probabilities = np.tile([0.25, 0.25, 0.50], (100, 1))
    decisions = np.ones(100, dtype=int)
    result = _validated_side_metrics(returns, y, probabilities, decisions, 1, 0.50)
    assert result["validated"] is False
    assert result["validated_win_rate_pct"] is None

def test_locked_test_side_validation_requires_at_least_60_percent_observed_accuracy():
    import numpy as np
    from phoenix3.engine import _validated_side_metrics

    returns = np.array([0.001] * 59 + [-0.001] * 41)
    y = np.where(returns > 0, 1, -1)
    probabilities = np.tile([0.25, 0.25, 0.50], (100, 1))
    decisions = np.ones(100, dtype=int)
    result = _validated_side_metrics(returns, y, probabilities, decisions, 1, 0.80)
    assert result["observed_win_rate_pct"] == 59.0
    assert result["validated"] is False

def test_locked_test_side_validation_does_not_couple_buy_and_sell():
    import numpy as np
    from phoenix3.engine import _validated_side_metrics

    returns = np.array([0.001] * 70 + [-0.001] * 30)
    y = np.where(returns > 0, 1, -1)
    probabilities = np.tile([0.25, 0.25, 0.50], (100, 1))
    decisions = np.ones(100, dtype=int)
    buy = _validated_side_metrics(returns, y, probabilities, decisions, 1, 0.80)
    sell = _validated_side_metrics(returns, y, probabilities, decisions, -1, 0.80)
    assert buy["validated"] is True
    assert sell["validated"] is False
    assert sell["signals"] == 0
    assert sell["wilson_95_pct_excluding_ties"] == [None, None]
    assert sell["expectancy_per_stake"] is None

def test_higher_timeframe_context_features_are_populated_and_causal():
    candles = sample()
    before = make_features(candles)
    columns = [
        "ret64", "ret96", "ret192", "ema_gap_55_200", "ema_slope_55",
        "regime_trend_efficiency_96", "regime_volatility_ratio_96",
        "structure_distance_prior_high_96_atr", "structure_distance_prior_low_96_atr",
        "structure_break_up_96", "structure_break_down_96",
    ]
    assert set(columns).issubset(before.columns)
    assert set(columns).issubset(FEATURES)
    assert before[columns].iloc[-2].notna().all()

    changed = candles.copy()
    changed.iloc[-1, changed.columns.get_loc("high")] *= 1.02
    changed.iloc[-1, changed.columns.get_loc("low")] *= 0.98
    changed.iloc[-1, changed.columns.get_loc("close")] *= 1.01
    after = make_features(changed)
    pd.testing.assert_series_equal(
        before[columns].iloc[-2], after[columns].iloc[-2], check_names=False
    )


def test_policy_confidence_calibration_and_threshold_rows_are_chronologically_separated():
    from phoenix3.engine import _split_purged_policy_rows

    rows = np.arange(500, 900)
    fit_rows, threshold_rows = _split_purged_policy_rows(rows, horizon=2, min_rows=100)
    assert fit_rows[0] == 500
    assert threshold_rows[-1] == 899
    assert fit_rows[-1] < threshold_rows[0]
    assert threshold_rows[0] - fit_rows[-1] == 3
    assert len(fit_rows) >= 100 and len(threshold_rows) >= 100


def test_policy_split_rejects_insufficient_rows_and_bad_order():
    from phoenix3.engine import _split_purged_policy_rows

    with pytest.raises(ValueError, match="Insufficient rows"):
        _split_purged_policy_rows(np.arange(150), horizon=2, min_rows=100)
    with pytest.raises(ValueError, match="increasing index"):
        _split_purged_policy_rows(np.array([1, 2, 2, 4]), horizon=2, min_rows=1)


def test_model_tournament_selects_only_by_development_log_loss():
    scorecard = {
        "candidate_a": {
            "selection_log_loss": 0.61,
            "locked_test_log_loss": 0.20
        },
        "candidate_b": {
            "selection_log_loss": 0.54,
            "locked_test_log_loss": 0.99
        }
    }
    assert _select_model_tournament_winner(scorecard) == "candidate_b"


def test_walk_forward_log_loss_penalizes_unstable_candidates():
    stable_probs = [
        np.array([[0.8, 0.1, 0.1], [0.1, 0.1, 0.8]]),
        np.array([[0.8, 0.1, 0.1], [0.1, 0.1, 0.8]]),
        np.array([[0.8, 0.1, 0.1], [0.1, 0.1, 0.8]])
    ]
    labels = [np.array([-1, 1])] * 3
    stable = _walk_forward_log_loss(stable_probs, labels)
    unstable_probs = [
        np.array([[0.8, 0.1, 0.1], [0.1, 0.1, 0.8]]),
        np.array([[0.2, 0.7, 0.1], [0.1, 0.7, 0.2]]),
        np.array([[0.8, 0.1, 0.1], [0.1, 0.1, 0.8]])
    ]
    unstable = _walk_forward_log_loss(unstable_probs, labels)
    assert stable["std_log_loss"] == 0
    assert unstable["std_log_loss"] > stable["std_log_loss"]
    assert unstable["robust_log_loss"] > unstable["mean_log_loss"]


def test_training_tournament_includes_diverse_regularized_model_candidates():
    from phoenix3.engine import _models
    candidates = _models(seed=91)
    assert set(candidates) == {
        "logistic", "logistic_strong_regularization",
        "extra_trees", "extra_trees_conservative",
        "random_forest", "random_forest_conservative",
        "hist_gradient", "hist_gradient_conservative", "temporal_window_mlp"
    }
    assert candidates["random_forest"] is not candidates["extra_trees"]
    assert candidates["extra_trees_conservative"] is not candidates["extra_trees"]
    assert candidates["hist_gradient_conservative"] is not candidates["hist_gradient"]
    # The conservative gradient challenger tests explicit class reweighting.
    assert candidates["hist_gradient_conservative"][-1].get_params()["class_weight"] == "balanced"


def test_oof_ensemble_weights_are_simplex_and_never_worse_than_best_single():
    from phoenix3.engine import _select_ensemble_weights
    rng = np.random.default_rng(2026)
    labels = [rng.choice([-1, 0, 1], size=90, p=[.34, .32, .34]) for _ in range(3)]
    candidates = {}
    for name, noise in (("a", .08), ("b", .11), ("c", .14)):
        folds = []
        for truth in labels:
            logits = np.full((len(truth), 3), .2)
            logits[np.arange(len(truth)), truth + 1] += 1.0
            logits += rng.normal(0, noise, logits.shape)
            logits = np.exp(logits - logits.max(axis=1, keepdims=True))
            folds.append(logits / logits.sum(axis=1, keepdims=True))
        candidates[name] = folds
    result = _select_ensemble_weights(candidates, labels)
    weights = np.array(list(result["weights"].values()))
    assert np.isfinite(weights).all()
    assert np.all(weights >= 0) and np.all(weights <= 1)
    assert np.isclose(weights.sum(), 1.0)
    assert result["mode"] in {"weighted_ensemble", "best_single_model"}
    assert result["ensemble_robust_log_loss"] <= result["best_single_robust_log_loss"] + 1e-8
    assert result["retained_only_if_better_than_best_single"] is True



def test_ensemble_weights_do_not_learn_from_final_validation_fold():
    from phoenix3.engine import _select_ensemble_weights
    rng = np.random.default_rng(20261231)
    labels = [rng.choice([-1, 0, 1], size=80) for _ in range(3)]
    candidates = {}
    for name in ("a", "b", "c"):
        candidates[name] = []
        for truth in labels:
            p = rng.uniform(.1, 1.0, size=(len(truth), 3))
            p /= p.sum(axis=1, keepdims=True)
            candidates[name].append(p)
    first = _select_ensemble_weights(candidates, labels)
    changed = {name: [fold.copy() for fold in folds]
               for name, folds in candidates.items()}
    changed_labels = [fold.copy() for fold in labels]
    # Corrupt only the last validation fold. Learned weights must remain unchanged.
    changed_labels[-1] = -changed_labels[-1]
    for name in changed:
        changed[name][-1] = changed[name][-1][:, ::-1]
    second = _select_ensemble_weights(changed, changed_labels)
    assert first["weights"] == second["weights"]
    assert first["weight_fit_folds"] == 2
    assert first["held_out_validation_fold"] == 2
    assert first["held_out_validation_only"] is True


def test_walk_forward_candidate_refits_and_never_uses_future_rows():
    from sklearn.linear_model import LogisticRegression
    rng = np.random.default_rng(23)
    X = rng.normal(size=(220, 3))
    y = np.where(X[:, 0] < -0.35, -1, np.where(X[:, 0] > 0.35, 1, 0))
    folds = [np.arange(120, 130), np.arange(150, 160), np.arange(180, 190)]
    calls = []
    def factory():
        calls.append(True)
        return LogisticRegression(max_iter=500)
    first = _walk_forward_candidate_score(X, y, folds, factory)
    assert len(calls) == 3
    changed_X = X.copy()
    changed_y = y.copy()
    changed_X[200:] = rng.normal(loc=100.0, size=changed_X[200:].shape)
    changed_y[200:] = -changed_y[200:]
    calls.clear()
    second = _walk_forward_candidate_score(changed_X, changed_y, folds, factory)
    assert len(calls) == 3
    assert first == second
    assert first["mean_brier_score"] >= 0
    assert len(first["fold_log_losses"]) == 3
    assert first["fold_rows"] == [10, 10, 10]


def test_walk_forward_candidate_rejects_invalid_or_overlapping_folds():
    from sklearn.linear_model import LogisticRegression
    rng = np.random.default_rng(31)
    X = rng.normal(size=(220, 3))
    y = np.where(X[:, 0] < -0.35, -1, np.where(X[:, 0] > 0.35, 1, 0))
    factory = lambda: LogisticRegression(max_iter=500)
    with pytest.raises(ValueError, match="ordered, disjoint"):
        _walk_forward_candidate_score(
            X, y, [np.arange(120, 130), np.arange(125, 135), np.arange(180, 190)], factory
        )
    with pytest.raises(ValueError, match="within the data"):
        _walk_forward_candidate_score(
            X, y, [np.arange(120, 130), np.arange(220, 230)], factory
        )


def test_walk_forward_candidate_rejects_fractional_or_nonfinite_labels():
    from sklearn.linear_model import LogisticRegression
    rng = np.random.default_rng(37)
    X = rng.normal(size=(220, 3))
    y = np.where(X[:, 0] < -0.35, -1, np.where(X[:, 0] > 0.35, 1, 0)).astype(float)
    folds = [np.arange(120, 130), np.arange(150, 160), np.arange(180, 190)]
    factory = lambda: LogisticRegression(max_iter=500)
    bad_fractional = y.copy()
    bad_fractional[0] = 0.5
    with pytest.raises(ValueError, match="exact classes"):
        _walk_forward_candidate_score(X, bad_fractional, folds, factory)
    bad_nan = y.copy()
    bad_nan[0] = np.nan
    with pytest.raises(ValueError, match="exact classes"):
        _walk_forward_candidate_score(X, bad_nan, folds, factory)


def test_model_tournament_rejects_invalid_selection_scores():
    with pytest.raises(ValueError, match="finite and non-negative"):
        _select_model_tournament_winner({"candidate": {"selection_log_loss": float("nan")}})



def test_hard_negative_review_is_development_only_and_separates_neutral_outcomes():
    from phoenix3.engine import _hard_negative_diagnostics
    y = np.array([1, 1, 0, 1, -1])
    p = np.array([
        [.05, .10, .85],  # correct BUY
        [.80, .10, .10],  # wrong high-confidence BUY/SELL direction
        [.05, .10, .85],  # directional prediction on neutral outcome
        [.10, .10, .80],  # correct BUY
        [.75, .10, .15],  # wrong high-confidence direction
    ])
    result = _hard_negative_diagnostics(y, p, timestamps=["a", "b", "c", "d", "e"])
    assert result["scope"] == "development_policy_selection_slice_only"
    assert result["directional_errors"] == 1
    assert result["high_confidence_directional_errors_at_least_60pct"] == 1
    assert result["neutral_outcomes_with_directional_prediction"] == 1
    assert result["training_reweighting_applied"] is False
    assert result["examples"][0]["timestamp"] == "b"


def test_feature_quality_diagnostics_use_training_rows_and_report_redundancy():
    import pandas as pd
    from phoenix3.engine import _feature_quality_diagnostics
    data = pd.DataFrame({
        "a": np.arange(10, dtype=float),
        "b": np.arange(10, dtype=float) * 2.0,
        "c": np.ones(10),
    })
    result = _feature_quality_diagnostics(data, np.arange(6))
    assert result["scope"] == "training_partition_only"
    assert result["feature_count"] == 3
    assert result["features"][2]["std_train"] == 0.0
    assert result["high_correlation_pairs"][0]["feature_a"] in {"a", "b"}
    assert result["note"] == "Diagnostics only; no feature is automatically removed."


def test_selective_directional_metrics_report_accuracy_and_coverage_without_claiming_win_probability():
    from phoenix3.engine import _walk_forward_selective_directional_metrics
    probabilities = [
        np.array([
            [0.90, 0.02, 0.08],
            [0.05, 0.05, 0.90],
            [0.40, 0.10, 0.50],
            [0.50, 0.00, 0.50],
        ])
    ]
    labels = [np.array([-1, 1, -1, 0])]
    report = _walk_forward_selective_directional_metrics(
        probabilities, labels, thresholds=(0.55, 0.80, 0.90)
    )
    low, high, strict = report["thresholds"]
    assert low["selected_rows"] == 3
    assert low["decisive_rows"] == 3
    assert low["wins"] == 2 and low["losses"] == 1
    assert low["accuracy_pct_excluding_wait"] == pytest.approx(200/3*1.0)
    assert high["selected_rows"] == 2
    assert high["decisive_rows"] == 2
    assert high["accuracy_pct_excluding_wait"] == 100.0
    assert strict["selected_rows"] == 2
    assert "not calibrated win probability" in report["definition"]
    assert high["coverage_pct_all_rows"] == 50.0
    assert high["wilson_95_pct"][0] < 100.0
    assert high["minimum_fold_decisive_rows"] == 2
    assert high["worst_fold_accuracy_pct"] == 100.0
    assert high["folds"][0]["wilson_95_pct"][0] < 100.0


def test_selective_directional_metrics_reject_invalid_thresholds():
    from phoenix3.engine import _walk_forward_selective_directional_metrics
    probs = [np.array([[0.4, 0.1, 0.5]])]
    labels = [np.array([1])]
    with pytest.raises(ValueError):
        _walk_forward_selective_directional_metrics(probs, labels, thresholds=(0.7, 0.6))



def test_causal_hard_negative_weights_are_training_only_and_bounded():
    from phoenix3.engine import _causal_hard_negative_sample_weights
    rng = np.random.default_rng(991)
    X = rng.normal(size=(240, 8))
    y = np.where(X[:, 0] > 0, 1, -1).astype(int)
    weights, report = _causal_hard_negative_sample_weights(X, y)
    assert weights.shape == (len(y),)
    assert np.isfinite(weights).all()
    assert weights.min() >= 1.0
    assert weights.max() <= 1.5
    # The first half is the initial history and cannot be scored by a model
    # trained on future rows.
    assert np.all(weights[:120] == 1.0)
    assert report["locked_test_used"] is False
    assert report["purged_rows_before_each_scored_block"] == 2


def test_pipeline_sample_weight_fit_uses_supported_final_estimator():
    from phoenix3.engine import _fit_with_sample_weights, _models
    rng = np.random.default_rng(992)
    X = rng.normal(size=(180, 5))
    y = np.where(X[:, 0] > 0, 1, -1).astype(int)
    weights = np.ones(len(y), dtype=float)
    weights[:10] = 1.5
    model = _models()["logistic"]
    assert _fit_with_sample_weights(model, X, y, weights) is True
    probabilities = model.predict_proba(X[:4])
    assert probabilities.shape[0] == 4

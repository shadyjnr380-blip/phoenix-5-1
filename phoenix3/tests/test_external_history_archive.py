from datetime import date, datetime, timezone
from types import SimpleNamespace
import numpy as np
import pandas as pd

from phoenix3 import external_history_archive as archive


def test_month_boundaries():
    assert archive._month_after(date(2026, 12, 1)) == date(2027, 1, 1)
    assert archive._month_end(date(2026, 2, 1)) == date(2026, 2, 28)



def test_fetch_month_uses_exact_utc_range_and_discards_boundary_bars(monkeypatch):
    class FakeDukascopy:
        class TimeUnit:
            MINUTE = "minute"
        class OfferSide:
            BID = "bid"
        @staticmethod
        def fetch_candles(**kwargs):
            assert kwargs["interval"] == 15
            assert kwargs["time_unit"] == "minute"
            assert kwargs["offer_side"] == "bid"
            assert kwargs["version"] == 1
            return [
                SimpleNamespace(timestamp=datetime(2025, 12, 31, 23, 45, tzinfo=timezone.utc),
                    open=1.0, high=1.1, low=0.9, close=1.0, volume=1),
                SimpleNamespace(timestamp=datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc),
                    open=1.0, high=1.1, low=0.9, close=1.0, volume=1),
                SimpleNamespace(timestamp=datetime(2026, 2, 1, 0, 0, tzinfo=timezone.utc),
                    open=1.0, high=1.1, low=0.9, close=1.0, volume=1),
            ]
    monkeypatch.setattr(archive, "_load_provider", lambda symbol: (FakeDukascopy, "EUR-USD"))
    frame = archive._fetch_month("EURUSD", date(2026, 1, 1), date(2026, 2, 1))
    assert len(frame) == 1
    assert frame.index[0] == pd.Timestamp("2026-01-01T00:00:00Z")


def test_archive_store_is_feed_and_symbol_isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "DB_PATH", tmp_path / "archive.sqlite3")
    archive._init_db()
    index = pd.date_range("2026-01-01", periods=2, freq="15min", tz="UTC")
    frame = pd.DataFrame({
        "open": [1.1, 1.2], "high": [1.11, 1.21],
        "low": [1.09, 1.19], "close": [1.105, 1.205], "volume": [1, 2],
    }, index=index)
    assert archive._store_month("EURUSD", frame, date(2026, 2, 1)) == 2
    assert archive._store_month("EURUSD", frame, date(2026, 2, 1)) == 0
    with archive._connect() as db:
        assert db.execute("SELECT COUNT(*) FROM external_fx_candles WHERE feed_id=?", (archive.FEED_ID,)).fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM external_fx_candles WHERE symbol='GBPUSD'").fetchone()[0] == 0


def test_archive_status_never_authorizes_live_or_execution(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "DB_PATH", tmp_path / "archive.sqlite3")
    monkeypatch.setattr(archive, "REPORT_PATH", tmp_path / "report.json")
    status = archive.archive_status()
    assert status["live_signal_allowed"] is False
    assert status["execution_validation_allowed"] is False
    assert status["feed_id"] == "DUKASCOPY_FX_BID_M15_ARCHIVE_V1"




def test_saved_history_is_revisited_on_schedule(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "DB_PATH", tmp_path / "archive.sqlite3")
    monkeypatch.setattr(archive, "RESEARCH_INTERVAL_SECONDS", 3600)
    archive._init_db()
    index = pd.date_range("2026-01-01", periods=120, freq="15min", tz="UTC")
    close = pd.Series([1.1 + (i % 9) * 0.0001 for i in range(len(index))], index=index)
    frame = pd.DataFrame({
        "open": close.shift(1).fillna(close.iloc[0]),
        "high": close + 0.0002,
        "low": close - 0.0002,
        "close": close,
        "volume": 1.0,
    }, index=index)
    archive._store_month("EURUSD", frame, date(2026, 2, 1))
    first = archive._review_if_due("EURUSD")
    assert first["status"] == "HISTORICAL_PATTERN_RESEARCH"
    assert archive._review_if_due("EURUSD") is None
    with archive._connect() as db:
        db.execute("UPDATE external_fx_research SET created_at=? WHERE symbol='EURUSD'",
                   ("2026-01-01T00:00:00+00:00",))
    second = archive._review_if_due("EURUSD")
    assert second["status"] == "HISTORICAL_PATTERN_RESEARCH"


def test_external_research_model_is_chronological_and_never_live(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "MODEL_DIR", tmp_path / "models")
    index = pd.date_range("2020-01-01", periods=1400, freq="15min", tz="UTC")
    rng = np.random.default_rng(19)
    changes = np.sin(np.arange(len(index)) / 7.0) * 0.00015 + rng.normal(0, 0.00012, len(index))
    close = pd.Series(1.1 + np.cumsum(changes), index=index)
    open_ = close.shift(1).fillna(close.iloc[0])
    frame = pd.DataFrame({
        "open": open_,
        "high": pd.concat([open_, close], axis=1).max(axis=1) + 0.0002,
        "low": pd.concat([open_, close], axis=1).min(axis=1) - 0.0002,
        "close": close,
        "volume": 1.0,
    }, index=index)
    report = archive._train_historical_research_model("EURUSD", frame)
    assert report["status"] == "RESEARCH_ONLY_MODEL_TRAINED"
    assert report["model_used_for_signals"] is False
    assert report["model_promotion_allowed"] is False
    assert report["locked_chronological_test"]["rows"] > 50
    assert (tmp_path / "models" / "EURUSD_historical_research.joblib").exists()
    assert report["test_start"] > report["validation_end"] > report["train_end"]


def test_research_report_is_explicitly_external_and_descriptive(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "DB_PATH", tmp_path / "archive.sqlite3")
    archive._init_db()
    index = pd.date_range("2026-01-01", periods=120, freq="15min", tz="UTC")
    close = pd.Series([1.1 + (i % 12) * 0.0001 for i in range(len(index))], index=index)
    frame = pd.DataFrame({
        "open": close.shift(1).fillna(close.iloc[0]),
        "high": close + 0.0002,
        "low": close - 0.0002,
        "close": close,
        "volume": 1.0,
    }, index=index)
    archive._store_month("EURUSD", frame, date(2026, 2, 1))
    report = archive._research_symbol("EURUSD")
    assert report["feed_id"] == archive.FEED_ID
    assert report["price_basis"] == "BID"
    assert "not Pocket Option OTC" in report["limitations"][0]
    assert report["pattern_counts"]["doji"] >= 0
    assert report["next_m15_bar_conditional_study"]["doji"]["observations"] >= 0
    assert report["next_m15_bar_conditional_study"]["label"].startswith("Next M15 Dukascopy BID")

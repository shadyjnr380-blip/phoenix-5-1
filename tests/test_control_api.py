import control_api


def test_control_api_exposes_dashboard_and_control_routes():
    paths = {route.path for route in control_api.app.routes}
    assert "/" in paths
    assert "/api/status" in paths
    assert "/api/signals/start" in paths
    assert "/api/signals/stop" in paths
    assert "/api/training/start" in paths
    assert "/api/training/stop" in paths
    assert "/api/predictions" in paths
    assert "/api/predictions/resolve" in paths
    assert "/api/learning/analyze" in paths
    assert "/api/telegram/verify" in paths


def test_control_api_does_not_assume_pocket_feed_is_connected(monkeypatch):
    monkeypatch.delenv("PHOENIX_CONTROL_TOKEN", raising=False)
    status = control_api._feed_status()
    assert status["status"] != "CONNECTED"



def test_prediction_journal_accepts_only_pocket_option_otc(monkeypatch, tmp_path):
    monkeypatch.setattr(control_api, "DB_PATH", tmp_path / "journal.sqlite3")
    control_api._init_db()
    prediction_id = control_api.record_prediction(
        symbol="EURUSD_otc",
        direction="BUY",
        created_at="2027-01-01T10:00:00+00:00",
        expiry_at="2027-01-01T10:15:00+00:00",
        entry_price=1.0653,
        confidence=0.71,
    )
    assert prediction_id > 0
    with control_api._db() as con:
        row = con.execute("SELECT symbol, direction, outcome FROM predictions").fetchone()
    assert tuple(row) == ("EURUSD_otc", "BUY", "PENDING")


def test_prediction_journal_rejects_other_symbols():
    import pytest
    with pytest.raises(ValueError):
        control_api.record_prediction(
            symbol="EURUSD",
            direction="BUY",
            created_at="2027-01-01T10:00:00+00:00",
            expiry_at="2027-01-01T10:15:00+00:00",
            entry_price=1.0653,
        )


def test_otc_training_uses_separate_candidate_and_wilson_gate():
    from phoenix.otc_training import _wilson_lower
    assert _wilson_lower(24, 30) > 0.5
    assert _wilson_lower(15, 30) < 0.5


def test_otc_candidate_export_requires_exact_pocket_option_provenance(monkeypatch):
    import pytest
    import phoenix.otc_training as training
    import sys, types
    runtime = types.ModuleType("phoenix.pocket_option_runtime")
    runtime.load_verified_otc_candles = lambda: {"symbol": "EURUSD", "source": "Dukascopy", "verified": True, "timeframes": {}}
    monkeypatch.setitem(sys.modules, "phoenix.pocket_option_runtime", runtime)
    with pytest.raises(RuntimeError, match="exact EURUSD_otc"):
        training._verified_frames()

import importlib
import sys

from fastapi.testclient import TestClient


def _load_app(monkeypatch, tmp_path):
    monkeypatch.setenv("ENGINE30_JOURNAL_DB", str(tmp_path / "phoenix-test.sqlite3"))
    monkeypatch.setenv("ENGINE30_CONTROL_TOKEN", "test-control-token-12345678901234567890")
    sys.modules.pop("feature_api", None)
    sys.modules.pop("control_api", None)
    api = importlib.import_module("control_api")
    return api, TestClient(api.app)


def test_telegram_setting_never_starts_or_stops_onebrain(monkeypatch, tmp_path):
    api, client = _load_app(monkeypatch, tmp_path)
    calls = []
    def adapter(name):
        if name in ("phoenix3.pocket_option_runtime:start_signal_loop", "phoenix3.pocket_option_runtime:stop_signal_loop"):
            return lambda: calls.append(name)
        if name == "phoenix3.pocket_option_runtime:signal_status":
            return lambda: {"status":"STOPPED","detail":"test state"}
        return None
    monkeypatch.setattr(api, "_adapter", adapter)
    headers = {"Authorization":"Bearer test-control-token-12345678901234567890"}
    response = client.post("/api/telegram/notifications", json={"enabled":True}, headers=headers)
    assert response.status_code == 200
    assert response.json()["predictions_enabled"] is True
    assert calls == []


def test_notifications_and_diagnostics_are_authenticated(monkeypatch, tmp_path):
    _, client = _load_app(monkeypatch, tmp_path)
    assert client.get("/api/notifications").status_code == 401
    assert client.get("/api/diagnostics").status_code == 401


def test_candle_timeframes_are_allowlisted(monkeypatch, tmp_path):
    _, client = _load_app(monkeypatch, tmp_path)
    headers = {"Authorization":"Bearer test-control-token-12345678901234567890"}
    response = client.get("/api/market/candles?timeframe_s=300", headers=headers)
    assert response.status_code == 200
    assert response.json()["timeframe_s"] == 300
    unsupported = client.get("/api/market/candles?timeframe_s=120", headers=headers)
    assert unsupported.status_code == 422

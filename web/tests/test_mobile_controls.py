from fastapi.testclient import TestClient
import os
import tempfile


def test_telegram_delivery_setting_does_not_start_brain(monkeypatch):
    db = tempfile.mktemp(prefix="phoenix-feature-test-", suffix=".sqlite3")
    monkeypatch.setenv("ENGINE30_JOURNAL_DB", db)
    monkeypatch.setenv("ENGINE30_CONTROL_TOKEN", "test-control-token-12345678901234567890")
    from control_api import app
    client = TestClient(app)
    headers = {"Authorization": "Bearer test-control-token-12345678901234567890"}
    response = client.post("/api/telegram/notifications", json={"enabled": True}, headers=headers)
    assert response.status_code == 200
    assert response.json()["predictions_enabled"] is True
    status = client.get("/api/status", headers=headers).json()
    assert status["signals"]["status"] == "STOPPED"


def test_mobile_read_endpoints_require_auth():
    from control_api import app
    client = TestClient(app)
    assert client.get("/api/notifications").status_code == 401
    assert client.get("/api/diagnostics").status_code == 401

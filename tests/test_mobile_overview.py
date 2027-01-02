"""Regression tests for the mobile overview contract (no network or broker access)."""

from web import control_api as api


def test_mobile_overview_is_read_only_and_uses_canonical_snapshots(monkeypatch):
    state_before = dict(api._state)
    sample_items = [{"id": n, "outcome": "PENDING"} for n in range(20)]
    monkeypatch.setattr(api, "status", lambda _=None: {"feed": {"status": "CONNECTED"}, "controls": {"start_signals": True}})
    monkeypatch.setattr(api, "get_telegram_notifications", lambda _=None: {"predictions_enabled": False})
    monkeypatch.setattr(api, "predictions", lambda _=None: {"items": sample_items})
    monkeypatch.setattr(api, "learning_report", lambda _=None: {"available": True, "status": "VALIDATED"})

    payload = api.mobile_overview(None)

    assert payload["schema_version"] == 1
    assert payload["status"]["feed"]["status"] == "CONNECTED"
    assert payload["telegram_delivery"]["predictions_enabled"] is False
    assert payload["predictions"]["count"] == 20
    assert len(payload["predictions"]["items"]) == 12
    assert payload["predictions"]["items"][0]["id"] == 0
    assert payload["learning"]["status"] == "VALIDATED"
    assert api._state == state_before


def test_mobile_overview_fails_closed_when_learning_report_is_unavailable(monkeypatch):
    monkeypatch.setattr(api, "status", lambda _=None: {"feed": {"status": "NOT CONNECTED"}})
    monkeypatch.setattr(api, "get_telegram_notifications", lambda _=None: {"predictions_enabled": False})
    monkeypatch.setattr(api, "predictions", lambda _=None: {"items": []})
    monkeypatch.setattr(
        api,
        "learning_report",
        lambda _=None: (_ for _ in ()).throw(api.HTTPException(status_code=503, detail="report unavailable")),
    )

    payload = api.mobile_overview(None)

    assert payload["learning"]["available"] is False
    assert payload["learning"]["status"] == "UNAVAILABLE"
    assert payload["predictions"]["count"] == 0

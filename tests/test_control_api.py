import control_api


def test_control_api_exposes_dashboard_and_control_routes():
    paths = {route.path for route in control_api.app.routes}
    assert "/" in paths
    assert "/api/status" in paths
    assert "/api/signals/start" in paths
    assert "/api/signals/stop" in paths
    assert "/api/training/start" in paths
    assert "/api/training/stop" in paths


def test_control_api_does_not_assume_pocket_feed_is_connected(monkeypatch):
    monkeypatch.delenv("PHOENIX_CONTROL_TOKEN", raising=False)
    status = control_api._feed_status()
    assert status["status"] != "CONNECTED"

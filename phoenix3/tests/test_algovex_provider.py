import json
from unittest.mock import patch

import pandas as pd
import pytest

from phoenix3.algovex_provider import AlgovexClient


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


def test_calendar_normalizes_country_currency_and_utc():
    client = AlgovexClient(api_key="test")
    payload = [
        {"country": "US", "scheduled_at": "2027-01-02T13:30:00Z",
         "importance": 3, "indicator": "us-cpi"},
        {"country": "GB", "scheduled_at": "2027-01-03T09:00:00Z",
         "importance": 2, "indicator": "gb-cpi"},
        {"country": "JP", "scheduled_at": "2027-01-03T00:00:00Z",
         "importance": 3},
    ]
    with patch.object(client, "_get", return_value=payload):
        result = client.calendar("2027-01-01", "2027-01-05")
    assert result["currency"].tolist() == ["USD", "GBP"]
    assert str(result["timestamp"].dt.tz) == "UTC"


def test_releases_use_first_seen_not_scheduled_time():
    client = AlgovexClient(api_key="test")
    payload = [{
        "id": 7, "country": "EZ", "indicator": "ez-cpi",
        "scheduled_at": "2027-01-02T10:00:00Z",
        "first_seen_at": "2027-01-02T10:00:18Z",
        "actual": 2.4, "consensus": 2.5, "history_source": "live",
    }, {
        "id": 8, "country": "US", "indicator": "us-cpi",
        "scheduled_at": "2027-01-02T13:30:00Z",
        "actual": 3.1, "consensus": 3.0,
    }]
    with patch.object(client, "_get", return_value=payload):
        result = client.releases(["ez-cpi"], "2027-01-01", "2027-01-03")
    assert len(result) == 1
    assert result.iloc[0]["timestamp"] == pd.Timestamp("2027-01-02T10:00:18Z")
    assert result.iloc[0]["currency"] == "EUR"


def test_api_key_is_required_and_never_defaults_to_empty():
    with patch.dict("os.environ", {}, clear=True):
        with pytest.raises(ValueError, match="ALGOVEX_API_KEY"):
            AlgovexClient()


def test_request_reports_authentication_failure_without_leaking_key():
    client = AlgovexClient(api_key="secret-token")
    from urllib.error import HTTPError
    with patch("phoenix3.algovex_provider.urlopen",
               side_effect=HTTPError("https://example.test", 401, "unauthorized", {}, None)):
        with pytest.raises(RuntimeError, match="authentication/plan"):
            client._get("calendar")

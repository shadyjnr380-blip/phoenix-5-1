"""Optional Algovex economic-data adapter for PHOENIX 3 research.

Requires ALGOVEX_API_KEY. No credentials are stored in source or logged.
This adapter only retrieves data; it does not alter model features or inference.
"""
from __future__ import annotations

import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pandas as pd

BASE_URL = "https://algovex.ai/api/macro/v1"
COUNTRY_CURRENCY = {"US": "USD", "EZ": "EUR", "GB": "GBP",
                    "DE": "EUR", "FR": "EUR", "IT": "EUR",
                    "ES": "EUR", "NL": "EUR", "BE": "EUR",
                    "AT": "EUR", "IE": "EUR", "PT": "EUR",
                    "FI": "EUR", "GR": "EUR"}


class AlgovexClient:
    """Small stdlib HTTP client; pass api_key or set ALGOVEX_API_KEY."""

    def __init__(self, api_key=None, timeout=20):
        self.api_key = api_key or os.getenv("ALGOVEX_API_KEY")
        if not self.api_key:
            raise ValueError("Set ALGOVEX_API_KEY; never commit the key.")
        self.timeout = timeout

    def _get(self, path, params=None):
        query = urlencode(params or {})
        url = f"{BASE_URL}/{path.strip('/')}/"
        if query:
            url = f"{url}?{query}"
        request = Request(url, headers={
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "User-Agent": "PHOENIX-3-research/1.0",
        })
        try:
            with urlopen(request, timeout=self.timeout) as response:
                payload = response.read().decode("utf-8")
        except HTTPError as exc:
            if exc.code in (401, 403):
                raise RuntimeError(
                    f"Algovex authentication/plan access failed (HTTP {exc.code})."
                ) from exc
            if exc.code == 429:
                raise RuntimeError("Algovex rate limit reached; retry later.") from exc
            raise RuntimeError(f"Algovex request failed (HTTP {exc.code}).") from exc
        except (URLError, TimeoutError) as exc:
            raise RuntimeError("Algovex request failed; check network and retry.") from exc
        try:
            data = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise RuntimeError("Algovex returned invalid JSON.") from exc
        if isinstance(data, dict) and data.get("detail"):
            raise RuntimeError(f"Algovex API error: {data['detail']}")
        if isinstance(data, dict):
            for key in ("results", "data", "rows"):
                if isinstance(data.get(key), list):
                    return data[key]
        if isinstance(data, list):
            return data
        raise RuntimeError("Unexpected Algovex response shape.")

    def indicators(self, countries="US,EZ,GB"):
        """Return the provider indicator catalog for deliberate code selection."""
        return pd.DataFrame(self._get("indicators", {"country": countries}))

    def calendar(self, start, end, countries="US,EZ,GB", importance=1):
        """Return normalized high/medium/low scheduled events (UTC)."""
        rows = self._get("calendar", {
            "start": start, "end": end, "country": countries,
            "importance": importance,
        })
        records = []
        for row in rows:
            country = str(row.get("country", "")).upper()
            currency = COUNTRY_CURRENCY.get(country)
            scheduled = row.get("scheduled_at")
            if not currency or not scheduled:
                continue
            records.append({
                "timestamp": scheduled, "currency": currency,
                "importance": row.get("importance", 0),
                "indicator": row.get("indicator", ""),
                "event": row.get("event", row.get("name", "")),
                "source_status": row.get("source_status"),
            })
        frame = pd.DataFrame(records, columns=[
            "timestamp", "currency", "importance", "indicator", "event",
            "source_status",
        ])
        if len(frame):
            frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True, errors="coerce")
            frame = frame.dropna(subset=["timestamp"])
            frame["importance"] = pd.to_numeric(frame["importance"], errors="coerce")
            frame = frame.dropna(subset=["importance"]).sort_values("timestamp")
        return frame.reset_index(drop=True)

    def releases(self, indicator_codes, start, end, kind="initial"):
        """Fetch first prints by explicit indicator codes, preserving capture time.

        first_seen_at is used as the information-availability timestamp. The
        scheduled release time is deliberately not substituted if first_seen_at
        is absent, because doing so could introduce look-ahead into backtests.
        """
        codes = [str(code).strip() for code in indicator_codes if str(code).strip()]
        if not codes:
            return pd.DataFrame(columns=[
                "timestamp", "currency", "indicator", "actual", "consensus",
                "history_source", "release_id",
            ])
        records = []
        for code in codes:
            rows = self._get("releases", {
                "indicator": code, "start": start, "end": end, "kind": kind,
                "limit": 1000,
            })
            for row in rows:
                country = str(row.get("country", "")).upper()
                currency = COUNTRY_CURRENCY.get(country)
                available_at = row.get("first_seen_at")
                actual = row.get("actual")
                consensus = row.get("consensus")
                if not currency or not available_at or actual is None or consensus is None:
                    continue
                records.append({
                    "timestamp": available_at, "currency": currency,
                    "indicator": row.get("indicator", code),
                    "actual": actual, "consensus": consensus,
                    "history_source": row.get("history_source"),
                    "release_id": row.get("id"),
                    "scheduled_at": row.get("scheduled_at"),
                    "consensus_source": row.get("consensus_source"),
                })
        frame = pd.DataFrame(records)
        if frame.empty:
            return pd.DataFrame(columns=[
                "timestamp", "currency", "indicator", "actual", "consensus",
                "history_source", "release_id", "scheduled_at", "consensus_source",
            ])
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True, errors="coerce")
        frame["actual"] = pd.to_numeric(frame["actual"], errors="coerce")
        frame["consensus"] = pd.to_numeric(frame["consensus"], errors="coerce")
        frame = frame.dropna(subset=["timestamp", "actual", "consensus"])
        return frame.sort_values("timestamp").drop_duplicates(
            ["release_id", "currency", "indicator"], keep="first"
        ).reset_index(drop=True)

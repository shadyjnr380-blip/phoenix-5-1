from __future__ import annotations
import logging
import os
from datetime import datetime, timedelta, timezone
import httpx

log = logging.getLogger("phoenix3.itick_probe")
BASE_URL = os.environ.get("ITICK_API_BASE_URL", "https://api-free.itick.org").rstrip("/")

async def verify_itick_auth(client: httpx.AsyncClient | None = None) -> dict:
    """Verify the Railway-held iTick token without ever logging or returning it."""
    token = os.environ.get("ITICK_API_TOKEN", "").strip()
    if not token:
        raise RuntimeError("ITICK_API_TOKEN is not configured")
    owns_client = client is None
    if owns_client:
        client = httpx.AsyncClient(timeout=20.0)
    try:
        response = await client.get(
            f"{BASE_URL}/forex/kline",
            params={"region": "GB", "code": "EURUSD", "kType": "1", "limit": "1"},
            headers={"accept": "application/json", "token": token},
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("code") != 0:
            raise RuntimeError(
                f"iTick authentication/API rejected request: code={payload.get('code') if isinstance(payload, dict) else 'invalid'} "
                f"message={payload.get('msg') if isinstance(payload, dict) else 'invalid response'}"
            )
        data = payload.get("data")
        if not isinstance(data, list):
            raise RuntimeError("iTick authenticated but returned an unexpected K-line data shape")
        result = {"authenticated": True, "bars_returned": len(data), "endpoint": "/forex/kline"}
        log.info("iTick authentication passed; endpoint=%s bars_returned=%d",
                 result["endpoint"], result["bars_returned"])
        return result
    finally:
        if owns_client:
            await client.aclose()


async def verify_itick_history_window(client: httpx.AsyncClient | None = None, days: int = 60) -> dict:
    """Check whether the free endpoint returns a useful older M1 page, not just its latest sample."""
    token = os.environ.get("ITICK_API_TOKEN", "").strip()
    if not token:
        raise RuntimeError("ITICK_API_TOKEN is not configured")
    target = datetime.now(timezone.utc) - timedelta(days=days)
    target_ms = int(target.timestamp() * 1000)
    owns_client = client is None
    if owns_client:
        client = httpx.AsyncClient(timeout=20.0)
    try:
        response = await client.get(
            f"{BASE_URL}/forex/kline",
            params={"region": "GB", "code": "EURUSD", "kType": "1",
                    "limit": "500", "et": str(target_ms)},
            headers={"accept": "application/json", "token": token},
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("code") != 0:
            raise RuntimeError("iTick historical probe was rejected by the API")
        data = payload.get("data")
        if not isinstance(data, list):
            raise RuntimeError("iTick historical probe returned an unexpected data shape")
        stamps = sorted(int(row["t"]) for row in data if isinstance(row, dict) and row.get("t") is not None)
        oldest = stamps[0] if stamps else None
        newest = stamps[-1] if stamps else None
        historical = bool(stamps) and newest <= target_ms
        result = {
            "bars_returned": len(data),
            "oldest_timestamp_ms": oldest,
            "newest_timestamp_ms": newest,
            "requested_end_timestamp_ms": target_ms,
            "historical_page_verified": historical and len(data) >= 100,
        }
        log.info(
            "iTick historical capability probe bars=%d historical_page_verified=%s oldest_ms=%s newest_ms=%s",
            len(data), result["historical_page_verified"], oldest, newest
        )
        return result
    finally:
        if owns_client:
            await client.aclose()

from __future__ import annotations
import logging
import os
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
            params={"region": "GB", "code": "EURUSD", "kType": "1", "limit": "500"},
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
        result = {"authenticated": True, "bars_returned": len(data), "endpoint": "/forex/kline", "first_bar_fields": sorted(data[0].keys()) if data else []}
        log.info("iTick authentication passed; endpoint=%s bars_returned=%d fields=%s",
                 result["endpoint"], result["bars_returned"], result["first_bar_fields"])
        return result
    finally:
        if owns_client:
            await client.aclose()

"""Verified Telegram delivery for PHOENIX 5.1 paper alerts.

Credentials are read only from environment variables. Never log or expose the bot token.
"""
from __future__ import annotations

import os
from typing import Any

import requests

API = "https://api.telegram.org"
TIMEOUT = 10


def _credentials() -> tuple[str, str]:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be configured.")
    return token, chat_id


def _call(method: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    token, _ = _credentials()
    response = requests.post(
        f"{API}/bot{token}/{method}",
        json=payload or {},
        timeout=TIMEOUT,
    )
    response.raise_for_status()
    data = response.json()
    if not data.get("ok"):
        raise RuntimeError(str(data.get("description", "Telegram API rejected the request.")))
    return data


def connection_status() -> bool:
    """True only when Telegram confirms the configured bot token with getMe."""
    try:
        data = _call("getMe")
        return bool(data.get("result", {}).get("is_bot"))
    except Exception:
        return False


def verify_delivery() -> dict[str, Any]:
    """Send a harmless test message and return Telegram's confirmed message id."""
    token, chat_id = _credentials()
    data = _call("sendMessage", {
        "chat_id": chat_id,
        "text": "PHOENIX 5.1: Telegram delivery test successful. Paper alerts are ready.",
        "disable_notification": True,
    })
    result = data.get("result") or {}
    return {
        "ok": True,
        "message_id": result.get("message_id"),
        "chat_id": str(result.get("chat", {}).get("id", chat_id)),
    }


def send_alert(message: str) -> dict[str, Any]:
    if not message or len(message) > 4096:
        raise ValueError("Telegram alert must contain 1–4096 characters.")
    data = _call("sendMessage", {"chat_id": _credentials()[1], "text": message})
    result = data.get("result") or {}
    return {"ok": True, "message_id": result.get("message_id")}

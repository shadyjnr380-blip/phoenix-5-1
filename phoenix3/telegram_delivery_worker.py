"""Standalone PHOENIX 3.0 PRO Telegram delivery worker.

The bot is a read-only client of the canonical gateway journal; it does not
collect prices, train models, or make independent predictions.
"""
import asyncio
import logging

from .telegram_bot import run_telegram_bot


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    asyncio.run(run_telegram_bot())

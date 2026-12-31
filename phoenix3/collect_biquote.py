from __future__ import annotations

import asyncio
import logging
import os

import httpx

from .biquote_collector import BiquoteM15Collector, PAIRS
from .itick_probe import verify_itick_auth, verify_itick_history_window
from .itick_collector import ItickCollector
from .telegram_bot import run_telegram_bot


async def run_itick():
    try:
        await asyncio.sleep(65)  # Let any previous process's free-tier request window expire.
        collector = ItickCollector()
        async with httpx.AsyncClient(timeout=30.0) as client:
            await verify_itick_auth(client)
            await asyncio.sleep(16)
            history_check = await verify_itick_history_window(client, days=collector.days)
            if not history_check["historical_page_verified"]:
                raise RuntimeError(
                    "iTick free endpoint did not return a useful historical page; "
                    "keeping Biquote as the active fallback"
                )
            await asyncio.sleep(16)
            await collector.backfill(client)
            try:
                await asyncio.to_thread(collector.train_and_validate)
            except Exception:
                logging.getLogger("phoenix3.collect_biquote").exception(
                    "iTick archive is available, but research model validation did not pass"
                )
            while True:
                try:
                    await collector.collect_latest(client)
                except Exception:
                    logging.getLogger("phoenix3.collect_biquote").exception(
                        "iTick live collection failed; retrying"
                    )
                await asyncio.sleep(16.0)
    except Exception:
        logging.getLogger("phoenix3.collect_biquote").exception(
            "iTick pipeline did not start; continuing with Biquote fallback"
        )


async def main():
    logging.basicConfig(
        level=os.environ.get("PHOENIX_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    db_path = os.environ.get("PHOENIX_DB_PATH", "/data/phoenix_biquote.sqlite3")
    interval = int(os.environ.get("PHOENIX_COLLECT_INTERVAL_SECONDS", "30"))
    logger = logging.getLogger("phoenix3.collect_biquote")
    logger.info("Starting PHOENIX 3 dual-source collectors pairs=%s database=%s", ",".join(PAIRS), db_path)
    itick_enabled = bool(os.environ.get("ITICK_API_TOKEN"))
    if not itick_enabled:
        logger.warning("ITICK_API_TOKEN is absent; Biquote fallback only")
    collectors = [BiquoteM15Collector(db_path=db_path, pair=pair) for pair in PAIRS]
    tasks = [collector.run_forever(interval_seconds=interval) for collector in collectors]
    if itick_enabled:
        tasks.append(run_itick())
    if os.environ.get("TELEGRAM_BOT_TOKEN"):
        logger.info("Telegram integration enabled; waiting for private chat /start")
        tasks.append(run_telegram_bot())
    else:
        logger.warning("TELEGRAM_BOT_TOKEN is absent; Telegram integration is built but inactive")
    await asyncio.gather(*tasks)


if __name__ == "__main__":
    asyncio.run(main())

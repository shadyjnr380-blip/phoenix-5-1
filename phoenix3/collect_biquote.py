from __future__ import annotations

import asyncio
import logging
import os

from .biquote_collector import BiquoteM15Collector, PAIRS
from .itick_probe import verify_itick_auth


async def main():
    logging.basicConfig(
        level=os.environ.get("PHOENIX_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    db_path = os.environ.get("PHOENIX_DB_PATH", "phoenix_biquote.sqlite3")
    interval = int(os.environ.get("PHOENIX_COLLECT_INTERVAL_SECONDS", "30"))
    logging.getLogger("phoenix3.collect_biquote").info(
        "Starting free Biquote collectors pairs=%s interval_seconds=%d database=%s",
        ",".join(PAIRS), interval, db_path,
    )
    if os.environ.get("ITICK_API_TOKEN"):
        try:
            await verify_itick_auth()
        except Exception as exc:
            logging.getLogger("phoenix3.collect_biquote").exception(
                "iTick authentication probe failed; retaining Biquote fallback (%s)", type(exc).__name__
            )
    else:
        logging.getLogger("phoenix3.collect_biquote").warning(
            "ITICK_API_TOKEN is absent; retaining Biquote fallback"
        )
    collectors = [
        BiquoteM15Collector(db_path=db_path, pair=pair)
        for pair in PAIRS
    ]
    await asyncio.gather(*(
        collector.run_forever(interval_seconds=interval)
        for collector in collectors
    ))


if __name__ == "__main__":
    asyncio.run(main())

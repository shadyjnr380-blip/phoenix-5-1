from __future__ import annotations

import asyncio
import logging
import os

from .biquote_collector import BiquoteM15Collector, PAIRS


async def main():
    logging.basicConfig(
        level=os.environ.get("PHOENIX_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    db_path = os.environ.get("PHOENIX_DB_PATH", "phoenix_biquote.sqlite3")
    interval = int(os.environ.get("PHOENIX_COLLECT_INTERVAL_SECONDS", "30"))
    backfill_days = float(os.environ.get("PHOENIX_BACKFILL_DAYS", "30"))
    logging.getLogger("phoenix3.collect_biquote").info(
        "Starting free Biquote collectors pairs=%s interval_seconds=%d database=%s",
        ",".join(PAIRS), interval, db_path,
    )
    collectors = [
        BiquoteM15Collector(db_path=db_path, pair=pair)
        for pair in PAIRS
    ]
    logging.getLogger("phoenix3.collect_biquote").info(
        "Starting same-feed historical backfill days=%s", backfill_days
    )
    results = await asyncio.gather(*(
        collector.backfill_history(days=backfill_days)
        for collector in collectors
    ), return_exceptions=True)
    for pair, result in zip(PAIRS, results):
        if isinstance(result, Exception):
            logging.getLogger("phoenix3.collect_biquote").exception(
                "Historical backfill failed pair=%s error=%s", pair, result
            )
        else:
            logging.getLogger("phoenix3.collect_biquote").info(
                "Historical backfill complete pair=%s result=%s", pair, result
            )
    await asyncio.gather(*(
        collector.run_forever(interval_seconds=interval)
        for collector in collectors
    ))


if __name__ == "__main__":
    asyncio.run(main())

from __future__ import annotations

import asyncio
import os

from .biquote_collector import BiquoteM15Collector


async def main():
    db_path = os.environ.get("PHOENIX_DB_PATH", "phoenix_biquote.sqlite3")
    interval = int(os.environ.get("PHOENIX_COLLECT_INTERVAL_SECONDS", "60"))
    collector = BiquoteM15Collector(db_path=db_path)
    await collector.run_forever(interval_seconds=interval)


if __name__ == "__main__":
    asyncio.run(main())

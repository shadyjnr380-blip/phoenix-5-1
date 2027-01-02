"""Private API and process entrypoint for the persistent external-history worker."""
from __future__ import annotations

import hmac
import os

from fastapi import Depends, FastAPI, Header, HTTPException

from .external_history_archive import archive_status, latest_reports, start_worker, stop_worker

app = FastAPI(title="PHOENIX OneBrain Historical Archive Worker", docs_url=None, redoc_url=None)


def require_archive_token(authorization: str | None = Header(default=None)) -> None:
    expected = os.environ.get("PHOENIX_ARCHIVE_API_TOKEN", "")
    supplied = authorization.removeprefix("Bearer ").strip() if authorization else ""
    if not expected or not supplied or not hmac.compare_digest(supplied, expected):
        raise HTTPException(status_code=401, detail="Archive worker access denied.")


@app.on_event("startup")
def start_archive_worker():
    start_worker()


@app.on_event("shutdown")
def stop_archive_worker():
    stop_worker()


@app.get("/health")
def health():
    status = archive_status()
    return {
        "status": "ok",
        "service": "PHOENIX OneBrain Historical Archive",
        "worker_status": status.get("status"),
        "feed_id": status.get("feed_id"),
    }


@app.get("/api/archive/status")
def read_archive_status(_: None = Depends(require_archive_token)):
    return archive_status()


@app.get("/api/archive/research")
def read_archive_research(_: None = Depends(require_archive_token)):
    return latest_reports()

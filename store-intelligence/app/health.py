"""
Health endpoint: GET /health

Returns service status, last event timestamp per store,
and STALE_FEED warning if >10 min lag.
"""
from datetime import datetime, timezone

import structlog
from fastapi import APIRouter
from sqlite3 import OperationalError

from app.db import get_db
from app.logging_config import RequestLogger
from app.models import HealthResponse, StoreHealth

router = APIRouter()
logger = structlog.get_logger()

_start_time = datetime.now(timezone.utc)


@router.get("/health", response_model=HealthResponse)
async def health_check():
    """Return service health status."""
    log = RequestLogger(endpoint="/health")
    with log:
        db_ok = True
        stores = []

        try:
            with get_db() as conn:
                # Get distinct store IDs
                store_rows = conn.execute(
                    "SELECT DISTINCT store_id FROM events"
                ).fetchall()

                for row in store_rows:
                    sid = row["store_id"]
                    last_ts = conn.execute(
                        "SELECT MAX(timestamp) FROM events WHERE store_id = ?",
                        (sid,),
                    ).fetchone()[0]
                    count = conn.execute(
                        "SELECT COUNT(*) FROM events WHERE store_id = ?",
                        (sid,),
                    ).fetchone()[0]

                    status = "OK"
                    if last_ts:
                        try:
                            last_dt = datetime.fromisoformat(last_ts.replace("Z", "+00:00"))
                            lag = (datetime.now(timezone.utc) - last_dt).total_seconds()
                            if lag > 600:  # 10 minutes
                                status = "STALE_FEED"
                        except (ValueError, AttributeError):
                            pass
                    else:
                        status = "NO_DATA"

                    stores.append(StoreHealth(
                        store_id=sid,
                        last_event_timestamp=last_ts,
                        events_count=count,
                        status=status,
                    ))

                # If no stores with events, include default
                if not stores:
                    stores.append(StoreHealth(
                        store_id="ST1008",
                        last_event_timestamp=None,
                        events_count=0,
                        status="NO_DATA",
                    ))

        except OperationalError:
            db_ok = False

        uptime = (datetime.now(timezone.utc) - _start_time).total_seconds()

        return HealthResponse(
            status="healthy" if db_ok else "degraded",
            uptime_seconds=round(uptime, 1),
            database_connected=db_ok,
            stores=stores,
        )

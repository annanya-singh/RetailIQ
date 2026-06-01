"""
Ingestion endpoint: POST /events/ingest
- Accepts batches of up to 500 events
- Idempotent by event_id (ON CONFLICT IGNORE)
- Partial success on malformed events
"""
import json
from typing import Any

import structlog
from fastapi import APIRouter, HTTPException

from app.db import get_db
from app.logging_config import RequestLogger
from app.models import EventIn, IngestResponse

router = APIRouter()
logger = structlog.get_logger()


@router.post("/events/ingest", response_model=IngestResponse)
async def ingest_events(events: list[EventIn]):
    """Ingest a batch of events. Idempotent by event_id."""
    log = RequestLogger(endpoint="/events/ingest", store_id="")
    with log:
        if len(events) > 500:
            raise HTTPException(status_code=422, detail="Batch size exceeds 500")

        ingested = 0
        duplicates = 0
        errors = []

        with get_db() as conn:
            for event in events:
                try:
                    cursor = conn.execute(
                        """INSERT OR IGNORE INTO events
                           (event_id, store_id, camera_id, visitor_id,
                            event_type, timestamp, zone_id, dwell_ms,
                            is_staff, confidence, metadata)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            event.event_id,
                            event.store_id,
                            event.camera_id,
                            event.visitor_id,
                            event.event_type,
                            event.timestamp,
                            event.zone_id,
                            event.dwell_ms,
                            1 if event.is_staff else 0,
                            event.confidence,
                            event.metadata.model_dump_json(),
                        ),
                    )
                    if cursor.rowcount > 0:
                        ingested += 1
                    else:
                        duplicates += 1
                except Exception as e:
                    errors.append({
                        "event_id": event.event_id,
                        "error": str(e),
                    })

        resp = IngestResponse(
            ingested=ingested,
            duplicates_skipped=duplicates,
            errors=errors,
        )
        log.log_ingest(len(events), 200)
        return resp


@router.get("/events/count")
async def event_count(store_id: str = None):
    """Get event count, optionally filtered by store."""
    with get_db() as conn:
        if store_id:
            count = conn.execute(
                "SELECT COUNT(*) FROM events WHERE store_id = ?", (store_id,)
            ).fetchone()[0]
        else:
            count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    return {"store_id": store_id, "event_count": count}

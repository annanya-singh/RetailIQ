"""
Funnel computation: GET /stores/{id}/funnel

Builds the conversion funnel: Entry → Zone Visit → Billing Queue → Purchase.
Session is the unit (not raw events). Re-entries do not double-count.
"""
from collections import defaultdict
from datetime import datetime, timezone

import structlog
from fastapi import APIRouter

from app.db import get_db
from app.logging_config import RequestLogger
from app.models import FunnelStage, StoreFunnel

router = APIRouter()
logger = structlog.get_logger()


@router.get("/stores/{store_id}/funnel", response_model=StoreFunnel)
async def get_store_funnel(store_id: str):
    """Return conversion funnel with counts and drop-off rates."""
    log = RequestLogger(store_id=store_id, endpoint="/stores/{id}/funnel")
    with log:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        stages = []

        with get_db() as conn:
            # Stage 1: ENTRY — unique non-staff visitors who entered
            entries = conn.execute(
                """SELECT COUNT(DISTINCT visitor_id)
                   FROM events
                   WHERE store_id = ?
                     AND is_staff = 0
                     AND event_type = 'ENTRY'
                     AND timestamp >= ?""",
                (store_id, today),
            ).fetchone()[0]

            # Stage 2: ZONE_VISIT — visitors who entered at least one product zone
            zone_visits = conn.execute(
                """SELECT COUNT(DISTINCT e.visitor_id)
                   FROM events e
                   JOIN events e2 ON e.visitor_id = e2.visitor_id
                   WHERE e.store_id = ?
                     AND e.is_staff = 0
                     AND e.event_type = 'ENTRY'
                     AND e.timestamp >= ?
                     AND e2.event_type = 'ZONE_ENTER'
                     AND e2.store_id = ?
                     AND e2.is_staff = 0""",
                (store_id, today, store_id),
            ).fetchone()[0]

            # Stage 3: BILLING_QUEUE — visitors who joined billing queue
            billing_queue = conn.execute(
                """SELECT COUNT(DISTINCT visitor_id)
                   FROM events
                   WHERE store_id = ?
                     AND is_staff = 0
                     AND event_type = 'BILLING_QUEUE_JOIN'
                     AND timestamp >= ?""",
                (store_id, today),
            ).fetchone()[0]

            # Stage 4: PURCHASE — visitors linked to POS transactions
            purchases = conn.execute(
                """SELECT COUNT(DISTINCT e.visitor_id)
                   FROM events e
                   JOIN pos_transactions p ON p.store_id = e.store_id
                   WHERE e.store_id = ?
                     AND e.is_staff = 0
                     AND e.event_type IN ('ZONE_ENTER', 'BILLING_QUEUE_JOIN')
                     AND e.zone_id = 'BILLING_COUNTER'
                     AND e.timestamp >= ?
                     AND (
                         CAST(strftime('%s', p.timestamp) AS INTEGER)
                         - CAST(strftime('%s', e.timestamp) AS INTEGER)
                     ) BETWEEN 0 AND 300""",
                (store_id, today),
            ).fetchone()[0]

        # Build funnel with drop-off
        funnel_data = [
            ("ENTRY", entries),
            ("ZONE_VISIT", zone_visits),
            ("BILLING_QUEUE", billing_queue),
            ("PURCHASE", purchases),
        ]

        stages_list = []
        for i, (name, count) in enumerate(funnel_data):
            if i == 0:
                drop_off = 0.0
            else:
                prev_count = funnel_data[i - 1][1]
                drop_off = ((prev_count - count) / prev_count * 100) if prev_count > 0 else 0.0

            stages_list.append(FunnelStage(
                stage=name,
                count=count,
                drop_off_pct=round(drop_off, 1),
            ))

        return StoreFunnel(store_id=store_id, stages=stages_list)

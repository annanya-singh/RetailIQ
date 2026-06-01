"""
Metrics computation: GET /stores/{id}/metrics

Computes real-time store metrics from ingested events.
All metrics exclude is_staff=true events.
"""
from collections import defaultdict
from datetime import datetime, timezone
from typing import Optional

import structlog
from fastapi import APIRouter, HTTPException

from app.db import get_db
from app.logging_config import RequestLogger
from app.models import StoreMetrics

router = APIRouter()
logger = structlog.get_logger()


@router.get("/stores/{store_id}/metrics", response_model=StoreMetrics)
async def get_store_metrics(store_id: str):
    """Return real-time store metrics for today."""
    log = RequestLogger(store_id=store_id, endpoint="/stores/{id}/metrics")
    with log:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        with get_db() as conn:
            # 1. Unique visitors (non-staff)
            unique_visitors = conn.execute(
                """SELECT COUNT(DISTINCT visitor_id)
                   FROM events
                   WHERE store_id = ? AND is_staff = 0
                     AND timestamp >= ?""",
                (store_id, today),
            ).fetchone()[0]

            # 2. Conversion rate: unique visitors who appear in billing zone
            # within 5 min of a POS transaction
            converted = conn.execute(
                """SELECT COUNT(DISTINCT e.visitor_id)
                   FROM events e
                   JOIN pos_transactions p ON p.store_id = e.store_id
                   WHERE e.store_id = ?
                     AND e.is_staff = 0
                     AND e.event_type IN ('ZONE_ENTER', 'BILLING_QUEUE_JOIN')
                     AND e.zone_id = 'BILLING_COUNTER'
                     AND e.timestamp >= ?
                     AND p.timestamp >= ?
                     AND (
                         CAST(strftime('%s', p.timestamp) AS INTEGER)
                         - CAST(strftime('%s', e.timestamp) AS INTEGER)
                     ) BETWEEN 0 AND 300""",
                (store_id, today, today),
            ).fetchone()[0]

            conversion_rate = converted / unique_visitors if unique_visitors > 0 else 0.0

            # 3. Average dwell per zone (non-staff)
            rows = conn.execute(
                """SELECT zone_id, AVG(dwell_ms) as avg_dwell
                   FROM events
                   WHERE store_id = ?
                     AND is_staff = 0
                     AND event_type = 'ZONE_DWELL'
                     AND zone_id IS NOT NULL
                     AND timestamp >= ?
                   GROUP BY zone_id""",
                (store_id, today),
            ).fetchall()
            avg_dwell = {row["zone_id"]: round(row["avg_dwell"] / 1000, 1)
                         for row in rows}

            # 4. Current queue depth (non-staff in billing zone with recent QUEUE_JOIN)
            # Count visitors who joined billing queue and haven't left/abandoned
            # within the last 5 minutes
            current_depth = conn.execute(
                """SELECT COUNT(DISTINCT visitor_id)
                   FROM events
                   WHERE store_id = ?
                     AND is_staff = 0
                     AND event_type = 'BILLING_QUEUE_JOIN'
                     AND timestamp >= datetime('now', '-5 minutes')""",
                (store_id,),
            ).fetchone()[0]

            # Subtract those who abandoned in the same window
            abandoned = conn.execute(
                """SELECT COUNT(DISTINCT visitor_id)
                   FROM events
                   WHERE store_id = ?
                     AND is_staff = 0
                     AND event_type = 'BILLING_QUEUE_ABANDON'
                     AND timestamp >= datetime('now', '-5 minutes')""",
                (store_id,),
            ).fetchone()[0]

            queue_depth = max(0, current_depth - abandoned)

            # 5. Abandonment rate
            total_queue_joins = conn.execute(
                """SELECT COUNT(DISTINCT visitor_id)
                   FROM events
                   WHERE store_id = ?
                     AND is_staff = 0
                     AND event_type = 'BILLING_QUEUE_JOIN'
                     AND timestamp >= ?""",
                (store_id, today),
            ).fetchone()[0]

            total_abandons = conn.execute(
                """SELECT COUNT(DISTINCT visitor_id)
                   FROM events
                   WHERE store_id = ?
                     AND is_staff = 0
                     AND event_type = 'BILLING_QUEUE_ABANDON'
                     AND timestamp >= ?""",
                (store_id, today),
            ).fetchone()[0]

            abandonment_rate = (
                total_abandons / total_queue_joins
                if total_queue_joins > 0 else 0.0
            )

        return StoreMetrics(
            store_id=store_id,
            timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            unique_visitors=unique_visitors,
            conversion_rate=round(conversion_rate, 4),
            avg_dwell_per_zone=avg_dwell,
            current_queue_depth=queue_depth,
            abandonment_rate=round(abandonment_rate, 4),
        )

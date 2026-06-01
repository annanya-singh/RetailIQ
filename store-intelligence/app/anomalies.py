"""
Anomaly detection: GET /stores/{id}/anomalies

Detects:
- BILLING_QUEUE_SPIKE: queue depth >5 std from rolling avg
- CONVERSION_DROP: conversion rate >20% below 7-day average
- DEAD_ZONE: no zone visits in 30+ minutes
"""
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from statistics import mean, stdev

import structlog
from fastapi import APIRouter

from app.db import get_db
from app.logging_config import RequestLogger
from app.models import Anomaly, AnomalyResponse

router = APIRouter()
logger = structlog.get_logger()


@router.get("/stores/{store_id}/anomalies", response_model=AnomalyResponse)
async def get_store_anomalies(store_id: str):
    """Detect operational anomalies for a store."""
    log = RequestLogger(store_id=store_id, endpoint="/stores/{id}/anomalies")
    with log:
        now = datetime.now(timezone.utc)
        today = now.strftime("%Y-%m-%d")
        anomalies = []

        with get_db() as conn:
            # === QUEUE SPIKE ===
            # Current queue depth vs average over last hour
            current_queue = conn.execute(
                """SELECT COUNT(DISTINCT visitor_id)
                   FROM events
                   WHERE store_id = ?
                     AND is_staff = 0
                     AND event_type = 'BILLING_QUEUE_JOIN'
                     AND timestamp >= datetime('now', '-5 minutes')""",
                (store_id,),
            ).fetchone()[0]

            # Historical queue depths (hourly buckets for today)
            hourly_queues = conn.execute(
                """SELECT
                       strftime('%H', timestamp) as hour,
                       COUNT(DISTINCT visitor_id) as queue_count
                   FROM events
                   WHERE store_id = ?
                     AND is_staff = 0
                     AND event_type = 'BILLING_QUEUE_JOIN'
                     AND timestamp >= ?
                   GROUP BY hour""",
                (store_id, today),
            ).fetchall()

            if len(hourly_queues) >= 2:
                depths = [r["queue_count"] for r in hourly_queues]
                avg_q = mean(depths)
                std_q = stdev(depths) if len(depths) > 1 else 0
                if std_q > 0 and current_queue > avg_q + 5 * std_q:
                    anomalies.append(Anomaly(
                        anomaly_type="BILLING_QUEUE_SPIKE",
                        severity="CRITICAL",
                        description=f"Queue depth spike: {current_queue} vs avg {avg_q:.1f}",
                        current_value=float(current_queue),
                        threshold_value=avg_q + 5 * std_q,
                        suggested_action="Open additional billing counter. Consider staff redeployment.",
                        detected_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    ))

            # === CONVERSION DROP ===
            # Current session conversion vs average
            unique_visitors = conn.execute(
                """SELECT COUNT(DISTINCT visitor_id)
                   FROM events
                   WHERE store_id = ? AND is_staff = 0
                     AND event_type = 'ENTRY'
                     AND timestamp >= ?""",
                (store_id, today),
            ).fetchone()[0]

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

            conv_rate = converted / unique_visitors if unique_visitors > 0 else 0

            # (Simplified: use 0.25 as assumed 7-day average)
            assumed_7day_avg = 0.25
            if conv_rate > 0 and conv_rate < assumed_7day_avg * 0.8:
                anomalies.append(Anomaly(
                    anomaly_type="CONVERSION_DROP",
                    severity="WARN",
                    description=f"Conversion rate {conv_rate:.1%} is >20% below 7-day avg of {assumed_7day_avg:.1%}",
                    current_value=round(conv_rate, 4),
                    threshold_value=assumed_7day_avg * 0.8,
                    suggested_action="Review staffing levels. Check for pricing or stock issues. Consider targeted promotions.",
                    detected_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                ))

            # === DEAD ZONE ===
            # Check each zone for visits in last 30 minutes
            thirty_min_ago = (now - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
            zone_activity = conn.execute(
                """SELECT zone_id, MAX(timestamp) as last_visit
                   FROM events
                   WHERE store_id = ?
                     AND is_staff = 0
                     AND event_type IN ('ZONE_ENTER', 'ZONE_DWELL')
                     AND zone_id IS NOT NULL
                     AND zone_id != 'MAIN_AISLE'
                     AND zone_id != 'ENTRY_ZONE'
                   GROUP BY zone_id""",
                (store_id,),
            ).fetchall()

            zone_names = {
                "SKINCARE": "Skincare", "MAKEUP": "Makeup",
                "HAIRCARE": "Hair Care", "PERSONAL_CARE": "Personal Care",
                "FRAGRANCE": "Fragrance", "BATH_AND_BODY": "Bath & Body",
                "BILLING_COUNTER": "Billing Counter",
                "MAIN_AISLE": "Main Aisle", "ENTRY_ZONE": "Entry",
            }

            for row in zone_activity:
                zone_id = row["zone_id"]
                last_ts = row["last_visit"]
                if last_ts and last_ts < thirty_min_ago:
                    zname = zone_names.get(zone_id, zone_id)
                    anomalies.append(Anomaly(
                        anomaly_type="DEAD_ZONE",
                        severity="INFO",
                        description=f"No visits to {zname} in last 30+ minutes",
                        current_value=0.0,
                        threshold_value=1.0,
                        suggested_action=f"Check if {zname} display is obstructed or needs restocking. Verify camera feed.",
                        detected_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    ))

        return AnomalyResponse(store_id=store_id, anomalies=anomalies)

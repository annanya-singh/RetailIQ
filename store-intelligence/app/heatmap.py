"""
Heatmap data: GET /stores/{id}/heatmap

Returns zone visit frequency + avg dwell, normalised 0–100.
Includes data_confidence flag if fewer than 20 sessions in window.
"""
from collections import defaultdict
from datetime import datetime, timezone

import structlog
from fastapi import APIRouter

from app.db import get_db
from app.logging_config import RequestLogger
from app.models import StoreHeatmap, ZoneHeatmap

router = APIRouter()
logger = structlog.get_logger()


@router.get("/stores/{store_id}/heatmap", response_model=StoreHeatmap)
async def get_store_heatmap(store_id: str):
    """Return zone heatmap data normalised 0-100."""
    log = RequestLogger(store_id=store_id, endpoint="/stores/{id}/heatmap")
    with log:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        with get_db() as conn:
            # Count unique sessions (visitors) today
            session_count = conn.execute(
                """SELECT COUNT(DISTINCT visitor_id)
                   FROM events
                   WHERE store_id = ? AND is_staff = 0
                     AND timestamp >= ?""",
                (store_id, today),
            ).fetchone()[0]
            data_confidence = "HIGH" if session_count >= 20 else "LOW"

            # Zone visit frequency and avg dwell
            rows = conn.execute(
                """SELECT
                       zone_id,
                       COUNT(DISTINCT visitor_id) as visit_freq,
                       AVG(dwell_ms) as avg_dwell
                   FROM events
                   WHERE store_id = ?
                     AND is_staff = 0
                     AND event_type IN ('ZONE_ENTER', 'ZONE_DWELL')
                     AND zone_id IS NOT NULL
                     AND timestamp >= ?
                   GROUP BY zone_id""",
                (store_id, today),
            ).fetchall()

            if not rows:
                return StoreHeatmap(store_id=store_id, zones=[])

            # Build zone data with normalisation
            zone_data = []
            max_freq = max(r["visit_freq"] for r in rows)

            # Display names
            zone_names = {
                "SKINCARE": "Skincare",
                "MAKEUP": "Makeup",
                "HAIRCARE": "Hair Care",
                "PERSONAL_CARE": "Personal Care",
                "FRAGRANCE": "Fragrance",
                "BATH_AND_BODY": "Bath & Body",
                "BILLING_COUNTER": "Billing Counter",
                "MAIN_AISLE": "Main Aisle",
            }

            for row in rows:
                zone_id = row["zone_id"]
                freq = row["visit_freq"]
                avg_dwell = (row["avg_dwell"] or 0) / 1000  # ms to seconds
                norm = round((freq / max_freq) * 100, 1) if max_freq > 0 else 0

                zone_data.append(ZoneHeatmap(
                    zone_id=zone_id,
                    display_name=zone_names.get(zone_id, zone_id),
                    visit_frequency=freq,
                    avg_dwell_seconds=round(avg_dwell, 1),
                    normalised_score=norm,
                    data_confidence=data_confidence,
                ))

            # Sort by normalised score descending
            zone_data.sort(key=lambda z: z.normalised_score, reverse=True)

            return StoreHeatmap(store_id=store_id, zones=zone_data)

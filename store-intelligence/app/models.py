"""
Pydantic models for API request/response schemas.
"""
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


# ── Event Schema ─────────────────────────────────────────────────

class EventMetadata(BaseModel):
    queue_depth: Optional[int] = None
    sku_zone: Optional[str] = None
    session_seq: int = 0


class EventIn(BaseModel):
    """Single event ingested by POST /events/ingest."""
    event_id: str = Field(..., description="Globally unique UUIDv4")
    store_id: str = Field(..., description="Store identifier")
    camera_id: str = Field(..., description="Camera identifier")
    visitor_id: str = Field(..., description="Unique per visit session")
    event_type: str = Field(..., description="Event type from catalogue")
    timestamp: str = Field(..., description="ISO-8601 UTC timestamp")
    zone_id: Optional[str] = None
    dwell_ms: int = 0
    is_staff: bool = False
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    metadata: EventMetadata = Field(default_factory=EventMetadata)


class IngestResponse(BaseModel):
    ingested: int = 0
    duplicates_skipped: int = 0
    errors: list[dict] = Field(default_factory=list)


# ── Store Metrics ────────────────────────────────────────────────

class StoreMetrics(BaseModel):
    store_id: str
    timestamp: str
    unique_visitors: int
    conversion_rate: float
    avg_dwell_per_zone: dict[str, float]
    current_queue_depth: int
    abandonment_rate: float


# ── Funnel ───────────────────────────────────────────────────────

class FunnelStage(BaseModel):
    stage: str
    count: int
    drop_off_pct: float = 0.0


class StoreFunnel(BaseModel):
    store_id: str
    stages: list[FunnelStage]


# ── Heatmap ──────────────────────────────────────────────────────

class ZoneHeatmap(BaseModel):
    zone_id: str
    display_name: str
    visit_frequency: int
    avg_dwell_seconds: float
    normalised_score: float
    data_confidence: str  # "HIGH" or "LOW"


class StoreHeatmap(BaseModel):
    store_id: str
    zones: list[ZoneHeatmap]


# ── Anomalies ────────────────────────────────────────────────────

class Anomaly(BaseModel):
    anomaly_type: str
    severity: str  # INFO / WARN / CRITICAL
    description: str
    current_value: float
    threshold_value: float
    suggested_action: str
    detected_at: str


class AnomalyResponse(BaseModel):
    store_id: str
    anomalies: list[Anomaly]


# ── Health ───────────────────────────────────────────────────────

class StoreHealth(BaseModel):
    store_id: str
    last_event_timestamp: Optional[str] = None
    events_count: int = 0
    status: str = "OK"  # OK, STALE_FEED, NO_DATA


class HealthResponse(BaseModel):
    status: str = "healthy"
    uptime_seconds: float
    database_connected: bool
    stores: list[StoreHealth]


# ── Error ────────────────────────────────────────────────────────

class ErrorResponse(BaseModel):
    error: str
    detail: Optional[str] = None
    trace_id: Optional[str] = None

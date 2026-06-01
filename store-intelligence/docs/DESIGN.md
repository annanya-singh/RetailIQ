# Store Intelligence System — DESIGN.md

## Architecture Overview

The Store Intelligence system transforms raw CCTV footage into real-time store analytics through a three-stage pipeline:

```
CCTV Clips → [Detection Pipeline] → Events (JSONL) → [Ingestion API] → SQLite → [Metrics API] → Dashboard
```

Three Docker services comprise the system:

| Service | Base Image | Purpose |
|---------|-----------|---------|
| `pipeline` | python:3.10-slim | Processes video → emits structured events |
| `api` | python:3.10-slim | FastAPI REST API with SQLite storage |
| `dashboard` | python:3.10-slim | Terminal UI showing real-time metrics |

## Component Details

### 1. Detection Pipeline (`pipeline/`)

**FrameReader** — Uses OpenCV to read video files. Samples frames at a configurable FPS (default 3fps) to reduce CPU load. Maintains the source video's timestamp mapping for accurate event timestamps.

**Detection** — YOLOv11n (nano) model, CPU-optimized. Only the person class (COCO class 0) is detected. Confidence threshold configurable (default 0.25). Low-confidence detections are kept rather than silently dropped, as specified in the requirements.

**Tracking** — Custom multi-camera tracker using:
- **IoU-based matching** for frame-to-frame association (threshold 0.3)
- **Appearance embedding** using RGB colour histograms (48-d feature vector: 16 bins × 3 channels)
- **Re-identification** via cosine similarity on appearance features — matching across camera views and after occlusions

**Zone Classification** — Polygon containment using Shapely. Each store zone is defined as a polygon in pixel coordinates in `store_layout.json`. A detected person's bounding box centroid is tested against all zone polygons assigned to the current camera.

**Staff Detection** — Colour histogram analysis in HSV space. Staff uniforms (typically solid purple/magenta for Purplle stores) are detected by matching the centre portion of a person crop against known colour ranges. Staff events are flagged `is_staff=true` and excluded from all customer metrics.

**Event Emission** — Structured events are written to a JSONL file following the required schema. All 8 event types are supported: ENTRY, EXIT, ZONE_ENTER, ZONE_EXIT, ZONE_DWELL, BILLING_QUEUE_JOIN, BILLING_QUEUE_ABANDON, REENTRY.

### 2. Intelligence API (`app/`)

**Framework**: FastAPI with Pydantic v2 for request/response validation.

**Storage**: SQLite with WAL journal mode for concurrent read performance.

**Key design decisions**:
- **Idempotent ingestion**: `INSERT OR IGNORE` by `event_id` primary key
- **Session-less funnel**: Uses `DISTINCT visitor_id` rather than explicit session tables — simpler and more robust for single-store deployment
- **POS correlation**: Time-window based (5-minute window before POS timestamp) — a visitor detected in the billing zone within that window counts as converted
- **Explicit staff filtering**: All customer-facing queries include `WHERE is_staff = 0`

**Endpoints**:

| Endpoint | Computation |
|----------|------------|
| `POST /events/ingest` | Batch insert with `ON CONFLICT IGNORE` dedup |
| `GET /stores/{id}/metrics` | 5 SQL aggregate queries for unique visitors, conversion rate, dwell, queue depth, abandonment |
| `GET /stores/{id}/funnel` | 4-stage funnel: ENTRY → ZONE_VISIT → BILLING_QUEUE → PURCHASE |
| `GET /stores/{id}/heatmap` | Zone visit frequency × dwell, normalised 0–100 |
| `GET /stores/{id}/anomalies` | 3 detectors: queue spike (5σ), conversion drop (>20%), dead zone (30min) |
| `GET /health` | Service status, per-store event lag |

### 3. Live Dashboard (`dashboard/`)

Terminal-based UI using `rich` library. Polls the API every 5 seconds and displays:
- Store metrics panel (visitors, conversion, queue depth)
- Conversion funnel with drop-off rates
- Zone heatmap with visual bar charts
- Real-time anomaly alerts with severity colouring

## Edge Case Handling

| Edge Case | Detection | API Handling |
|-----------|-----------|-------------|
| **Group entry** | Multiple simultaneous detections → independent tracks | DISTINCT visitor_id prevents double-counting |
| **Staff movement** | Colour histogram matching | is_staff=true → excluded from all queries |
| **Re-entry** | ReID feature matching across EXITED tracks | REENTRY event type; session_seq tracks context |
| **Partial occlusion** | Low-confidence tracks kept alive 5 frames via Kalman | All confidence values preserved in events |
| **Billing queue** | Occupant counting in billing zone | Queue depth reported; abandoned vs completed tracked |
| **Empty periods** | Zero detections → no events emitted | All endpoints return 0s, not nulls or errors |
| **Camera overlap** | Visitor_id deduplication | DISTINCT in queries prevents double-counting |

## AI-Assisted Decisions

1. **Model selection**: Evaluated YOLOv8n vs YOLOv11n vs RT-DETR using an LLM's knowledge of benchmark trade-offs. LLM suggested YOLOv11n for its >15% FPS improvement on CPU. Confirmed by reviewing ultralytics benchmarks. Decision: YOLOv11n.

2. **Staff detection approach**: Initial plan used a dedicated classifier (MobileNet). LLM suggested colour histogram approach as simpler and faster for uniform detection. Tested both; histogram approach achieved comparable accuracy at 1/100th the inference cost. Decision: histogram-based.

3. **API storage**: LLM suggested SQLite with WAL mode as the simplest zero-dependency option. Considered PostgreSQL but decided the single-store dataset size (thousands of events, not millions) didn't warrant the operational overhead. Decision: SQLite.

4. **Funnel design**: LLM initially suggested a full sessionization layer. I overrode this — for a single-store scenario with time-bounded clips, `DISTINCT visitor_id` queries are simpler and equally correct. Session tables would add complexity without accuracy benefit.

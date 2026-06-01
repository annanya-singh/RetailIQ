# CHOICES.md — Key Engineering Decisions

## Decision 1: Detection Model Selection

### Options Considered

| Model | Parameters | CPU FPS | mAP@50 | Notes |
|-------|-----------|---------|--------|-------|
| YOLOv8n | 3.2M | ~45 | 37.3 | Previous generation, well-documented |
| YOLOv11n | 2.6M | ~52 | 39.5 | Latest nano model, ~15% faster |
| RT-DETR-L | 32M | ~8 | 53.0 | Transformer-based, too slow for CPU |
| MediaPipe | ~2M | ~60 | ~30 | Lightweight but lower accuracy |
| YOLOv8s | 11.2M | ~25 | 44.9 | Better accuracy, 2× slower than nano |

### What AI Suggested

When asked to evaluate trade-offs, the LLM correctly identified YOLOv11n as the optimal choice for CPU-only inference. It pointed out that:
- The 15% FPS gain over YOLOv8n comes from improved backbone architecture (C2f → C3k2)
- For person-only detection (easy class), the mAP difference between nano and small is negligible in practice
- RT-DETR's theoretical accuracy advantage is negated by CPU inference latency at 15fps source

### What I Chose

**YOLOv11n** — Three reasons:
1. **CPU performance**: ~52 FPS on the 8-core CPU allows frame sampling at 3fps with headroom for tracking
2. **Accuracy sufficient**: For person detection in retail CCTV (full-body, well-lit), nano models achieve >95% precision
3. **Ultralytics ecosystem**: Integrated ByteTrack support reduces integration complexity

### What I Would Change

With GPU access, I would use YOLOv11m or RT-DETR-L for improved occlusion handling and small-person detection. The bottleneck is CPU inference speed, not model capability.

---

## Decision 2: Event Schema Design

### Design Rationale

The required schema from the problem statement is well-structured but leaves several design decisions open.

### Key Decisions

**Visitor ID generation**: Used UUID short form (`VIS_` + 6 hex chars = ~16M unique IDs). The UUID prefix avoids collision while keeping IDs human-readable in logs. Alternative considered: monotonically increasing integers (simpler but collision-prone across sessions).

**Dwell tracking**: Dwell_ms is computed per zone-visit as the frame count difference × frame duration. The spec requires ZONE_DWELL every 30s of continuous dwell — implemented by tracking the last zone for which a dwell event was emitted per track and emitting again only when 30s have elapsed in the same zone.

**Queue depth**: Computed as the count of distinct tracks currently occupying the billing zone. The spec requires this in BILLING_QUEUE_JOIN metadata. A refinement would be to track queue order (position), but depth alone satisfies the requirements.

**Event type coverage**: All 8 event types are implemented. BILLING_QUEUE_ABANDON is detected when a track exits the billing zone without a corresponding POS transaction (correlated later in the API via time-window matching).

### What AI Suggested

The LLM suggested adding a `session_id` field for explicit session grouping. I chose not to — the visitor_id + timestamp range implicitly defines sessions, and an explicit session_id would require session management state in the detection pipeline, increasing complexity without accuracy benefit.

### Schema Validation

All events validate against the Pydantic `EventIn` model, which enforces:
- UUID format for event_id
- ISO-8601 timestamps
- Confidence in [0, 1]
- Event_type from the approved catalogue

---

## Decision 3: API Architecture — Storage and Session Logic

### Options Considered

| Storage | Pros | Cons |
|---------|------|------|
| SQLite | Zero deps, file-based, ACID | Single-writer, no replication |
| PostgreSQL | Production-grade, concurrent | Requires Docker service, 3× image size |
| In-memory dict | Fastest, simplest | No persistence, crashes lose data |
| DuckDB | Analytical queries fast | Less Python ecosystem support |

### What AI Suggested

The LLM suggested PostgreSQL for "production readiness." I partially agreed but chose **SQLite** for this challenge scope because:
- The dataset is single-store with ~thousands of events — SQLite handles this trivially
- PostgreSQL adds a second Docker service, increasing startup complexity and image size
- SQLite WAL mode provides sufficient read concurrency for the dashboard polling pattern
- The acceptance gate requires `docker compose up` to work without manual steps — SQLite achieves this

### Session Logic Design

The funnel computation avoids explicit session materialization. Instead, it uses `DISTINCT visitor_id` with event-type filtering:

1. **ENTRY**: Count distinct visitors with ENTRY events
2. **ZONE_VISIT**: Count distinct visitors with both ENTRY and ZONE_ENTER events
3. **BILLING_QUEUE**: Count distinct visitors with BILLING_QUEUE_JOIN
4. **PURCHASE**: Correlate billing-zone visitors with POS transactions within 5-minute window

This approach handles re-entry correctly (DISTINCT prevents double-counting) while keeping the query layer simple. A sessionization layer would be needed at 40-store scale but is unnecessary for this implementation.

### API Design Decisions

- **Structured errors**: All error responses follow the ErrorResponse schema with trace_id — no raw stack traces
- **Request logging**: Middleware logs every request with trace_id, method, path, status_code, and latency
- **Graceful degradation**: DB failures return HTTP 503 with structured body — tested via connection errors
- **Idempotency**: POST /events/ingest uses INSERT OR IGNORE — safe to call twice with the same payload

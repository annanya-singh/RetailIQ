"""
Store Intelligence API — FastAPI application entrypoint.

Wires together: ingestion, metrics, funnel, heatmap, anomalies, health.
"""
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.db import init_db
from app.logging_config import RequestLogger, generate_trace_id, setup_logging, trace_id_var, store_id_var, endpoint_var
from app.models import ErrorResponse

# Setup structured logging
setup_logging()
logger = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize database on startup."""
    logger.info("Starting Store Intelligence API")
    init_db()
    yield
    logger.info("Shutting down Store Intelligence API")


app = FastAPI(
    title="Store Intelligence API",
    description="Real-time retail analytics from CCTV footage",
    version="1.0.0",
    lifespan=lifespan,
)


# ── Middleware ───────────────────────────────────────────────────

@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    """Add request context and structured logging for every request."""
    trace_id = generate_trace_id()
    trace_id_var.set(trace_id)
    
    # Extract store_id from path if present (e.g., /stores/ST1008/metrics)
    path_parts = request.url.path.split("/")
    store_id = ""
    if len(path_parts) >= 3 and path_parts[1] == "stores":
        store_id = path_parts[2]
    store_id_var.set(store_id)
    endpoint_var.set(request.url.path)

    start = datetime.now(timezone.utc)

    try:
        response = await call_next(request)
    except Exception as exc:
        logger.exception("Unhandled exception", exc_info=exc)
        return JSONResponse(
            status_code=503,
            content=ErrorResponse(
                error="service_unavailable",
                detail="Internal server error",
                trace_id=trace_id,
            ).model_dump(),
        )

    elapsed = (datetime.now(timezone.utc) - start).total_seconds() * 1000
    logger.info(
        "request",
        method=request.method,
        path=request.url.path,
        status_code=response.status_code,
        latency_ms=round(elapsed, 2),
        trace_id=trace_id,
    )
    response.headers["X-Trace-ID"] = trace_id
    return response


# ── Error handlers ──────────────────────────────────────────────

@app.exception_handler(404)
async def not_found(request: Request, exc):
    return JSONResponse(
        status_code=404,
        content=ErrorResponse(
            error="not_found",
            detail=f"Endpoint {request.url.path} not found",
            trace_id=trace_id_var.get(),
        ).model_dump(),
    )


@app.exception_handler(500)
async def server_error(request: Request, exc):
    return JSONResponse(
        status_code=500,
        content=ErrorResponse(
            error="internal_error",
            detail="An unexpected error occurred",
            trace_id=trace_id_var.get(),
        ).model_dump(),
    )


# ── Routes ──────────────────────────────────────────────────────

from app.ingestion import router as ingestion_router
from app.metrics import router as metrics_router
from app.funnel import router as funnel_router
from app.heatmap import router as heatmap_router
from app.anomalies import router as anomalies_router
from app.health import router as health_router

app.include_router(ingestion_router)
app.include_router(metrics_router)
app.include_router(funnel_router)
app.include_router(heatmap_router)
app.include_router(anomalies_router)
app.include_router(health_router)


# ── Root ────────────────────────────────────────────────────────

@app.get("/")
async def root():
    return {
        "service": "Store Intelligence API",
        "version": "1.0.0",
        "docs": "/docs",
    }

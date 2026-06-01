"""
Structured logging configuration for production observability.

Every log line includes: trace_id, store_id, endpoint, latency_ms, event_count, status_code.
"""
import logging
import sys
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Optional

import structlog

# Context variables for request-scoped data
trace_id_var: ContextVar[str] = ContextVar("trace_id", default="")
store_id_var: ContextVar[str] = ContextVar("store_id", default="")
endpoint_var: ContextVar[str] = ContextVar("endpoint", default="")


def get_trace_id() -> str:
    return trace_id_var.get()


def generate_trace_id() -> str:
    return uuid.uuid4().hex[:12]


def add_trace_context(logger, method_name, event_dict):
    """Add request context to every log entry."""
    event_dict["trace_id"] = trace_id_var.get() or "-"
    event_dict["store_id"] = store_id_var.get() or "-"
    event_dict["endpoint"] = endpoint_var.get() or "-"
    return event_dict


def setup_logging(level: str = "INFO"):
    """Configure structured JSON logging."""
    timestamper = structlog.processors.TimeStamper(fmt="iso", utc=True)

    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            add_trace_context,
            structlog.stdlib.add_log_level,
            timestamper,
            structlog.dev.ConsoleRenderer()
            if level == "DEBUG"
            else structlog.processors.JSONRenderer(),
        ],
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=getattr(logging, level.upper(), logging.INFO),
    )


class RequestLogger:
    """Context manager for logging API requests with performance tracking."""

    def __init__(self, store_id: Optional[str] = None, endpoint: str = ""):
        self.trace_id = generate_trace_id()
        self.store_id = store_id or ""
        self.endpoint = endpoint
        self.start_time: Optional[float] = None
        self.logger = structlog.get_logger()

    def __enter__(self):
        trace_id_var.set(self.trace_id)
        store_id_var.set(self.store_id)
        endpoint_var.set(self.endpoint)
        self.start_time = time.monotonic()
        return self

    def __exit__(self, *args):
        elapsed_ms = (time.monotonic() - self.start_time) * 1000 if self.start_time else 0
        self.logger.info("request_complete", latency_ms=round(elapsed_ms, 2))

    def log_ingest(self, event_count: int, status_code: int):
        elapsed = (time.monotonic() - self.start_time) * 1000 if self.start_time else 0
        self.logger.info(
            "ingest_complete",
            event_count=event_count,
            status_code=status_code,
            latency_ms=round(elapsed, 2),
        )

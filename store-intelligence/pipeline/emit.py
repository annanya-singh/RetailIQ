"""
Event schema definition and emission to JSONL.

Matches the required output schema from the problem statement.
"""
import json
import uuid
from datetime import datetime, timezone
from typing import Optional


class StoreEvent:
    """Structured event following the required output schema."""

    __slots__ = (
        "event_id", "store_id", "camera_id", "visitor_id",
        "event_type", "timestamp", "zone_id", "dwell_ms",
        "is_staff", "confidence", "metadata",
    )

    def __init__(
        self,
        store_id: str,
        camera_id: str,
        visitor_id: str,
        event_type: str,
        timestamp: str,
        zone_id: Optional[str] = None,
        dwell_ms: int = 0,
        is_staff: bool = False,
        confidence: float = 0.0,
        queue_depth: Optional[int] = None,
        sku_zone: Optional[str] = None,
        session_seq: int = 0,
    ):
        self.event_id = str(uuid.uuid4())
        self.store_id = store_id
        self.camera_id = camera_id
        self.visitor_id = visitor_id
        self.event_type = event_type
        self.timestamp = timestamp
        self.zone_id = zone_id
        self.dwell_ms = dwell_ms
        self.is_staff = is_staff
        self.confidence = confidence
        self.metadata = {
            "queue_depth": queue_depth,
            "sku_zone": sku_zone,
            "session_seq": session_seq,
        }

    def to_dict(self) -> dict:
        return {
            "event_id": self.event_id,
            "store_id": self.store_id,
            "camera_id": self.camera_id,
            "visitor_id": self.visitor_id,
            "event_type": self.event_type,
            "timestamp": self.timestamp,
            "zone_id": self.zone_id,
            "dwell_ms": self.dwell_ms,
            "is_staff": self.is_staff,
            "confidence": round(self.confidence, 2),
            "metadata": self.metadata,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict())


class EventEmitter:
    """Writes structured events to a JSONL output file."""

    def __init__(self, output_path: str, store_id: str):
        self.output_path = output_path
        self.store_id = store_id
        self._event_count = 0
        self._file = None

    def __enter__(self):
        self._file = open(self.output_path, "w")
        return self

    def __exit__(self, *args):
        if self._file:
            self._file.close()

    def emit(self, event: StoreEvent):
        self._file.write(event.to_json() + "\n")
        self._event_count += 1

    def emit_entry(self, camera_id: str, visitor_id: str, timestamp: str,
                   confidence: float, session_seq: int = 0):
        self.emit(StoreEvent(
            store_id=self.store_id,
            camera_id=camera_id,
            visitor_id=visitor_id,
            event_type="ENTRY",
            timestamp=timestamp,
            zone_id=None,
            is_staff=False,
            confidence=confidence,
            session_seq=session_seq,
        ))

    def emit_exit(self, camera_id: str, visitor_id: str, timestamp: str,
                  confidence: float):
        self.emit(StoreEvent(
            store_id=self.store_id,
            camera_id=camera_id,
            visitor_id=visitor_id,
            event_type="EXIT",
            timestamp=timestamp,
            zone_id=None,
            is_staff=False,
            confidence=confidence,
        ))

    def emit_zone_enter(self, camera_id: str, visitor_id: str, zone_id: str,
                        timestamp: str, confidence: float, is_staff: bool,
                        session_seq: int):
        self.emit(StoreEvent(
            store_id=self.store_id,
            camera_id=camera_id,
            visitor_id=visitor_id,
            event_type="ZONE_ENTER",
            timestamp=timestamp,
            zone_id=zone_id,
            is_staff=is_staff,
            confidence=confidence,
            sku_zone=zone_id,
            session_seq=session_seq,
        ))

    def emit_zone_exit(self, camera_id: str, visitor_id: str, zone_id: str,
                       timestamp: str, dwell_ms: int, confidence: float,
                       is_staff: bool, session_seq: int):
        self.emit(StoreEvent(
            store_id=self.store_id,
            camera_id=camera_id,
            visitor_id=visitor_id,
            event_type="ZONE_EXIT",
            timestamp=timestamp,
            zone_id=zone_id,
            dwell_ms=dwell_ms,
            is_staff=is_staff,
            confidence=confidence,
            sku_zone=zone_id,
            session_seq=session_seq,
        ))

    def emit_zone_dwell(self, camera_id: str, visitor_id: str, zone_id: str,
                        timestamp: str, dwell_ms: int, confidence: float,
                        is_staff: bool, session_seq: int):
        self.emit(StoreEvent(
            store_id=self.store_id,
            camera_id=camera_id,
            visitor_id=visitor_id,
            event_type="ZONE_DWELL",
            timestamp=timestamp,
            zone_id=zone_id,
            dwell_ms=dwell_ms,
            is_staff=is_staff,
            confidence=confidence,
            sku_zone=zone_id,
            session_seq=session_seq,
        ))

    def emit_billing_queue_join(self, camera_id: str, visitor_id: str,
                                timestamp: str, queue_depth: int,
                                confidence: float, is_staff: bool,
                                session_seq: int):
        self.emit(StoreEvent(
            store_id=self.store_id,
            camera_id=camera_id,
            visitor_id=visitor_id,
            event_type="BILLING_QUEUE_JOIN",
            timestamp=timestamp,
            zone_id="BILLING_COUNTER",
            is_staff=is_staff,
            confidence=confidence,
            queue_depth=queue_depth,
            sku_zone="BILLING_COUNTER",
            session_seq=session_seq,
        ))

    def emit_billing_queue_abandon(self, camera_id: str, visitor_id: str,
                                   timestamp: str, confidence: float,
                                   is_staff: bool, session_seq: int):
        self.emit(StoreEvent(
            store_id=self.store_id,
            camera_id=camera_id,
            visitor_id=visitor_id,
            event_type="BILLING_QUEUE_ABANDON",
            timestamp=timestamp,
            zone_id="BILLING_COUNTER",
            is_staff=is_staff,
            confidence=confidence,
            sku_zone="BILLING_COUNTER",
            session_seq=session_seq,
        ))

    def emit_reentry(self, camera_id: str, visitor_id: str, timestamp: str,
                     confidence: float, session_seq: int):
        self.emit(StoreEvent(
            store_id=self.store_id,
            camera_id=camera_id,
            visitor_id=visitor_id,
            event_type="REENTRY",
            timestamp=timestamp,
            zone_id=None,
            is_staff=False,
            confidence=confidence,
            session_seq=session_seq,
        ))

    @property
    def event_count(self) -> int:
        return self._event_count

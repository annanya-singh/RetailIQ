"""
SQLite database setup and connection management.

Tables:
  events     — Raw event store (dedup by event_id)
  sessions   — Derived visitor sessions for funnel computation
  pos_transactions — POS data for conversion calculation
"""
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Optional

import pandas as pd

DB_PATH = os.environ.get("DB_PATH", os.path.join(
    os.path.dirname(__file__), "..", "data", "store.db"
))

_local = threading.local()


def reset_connection():
    """Clear the thread-local connection cache (for testing)."""
    if hasattr(_local, "conn") and _local.conn is not None:
        _local.conn.close()
        _local.conn = None


def get_connection() -> sqlite3.Connection:
    """Get thread-local SQLite connection."""
    if not hasattr(_local, "conn") or _local.conn is None:
        _local.conn = sqlite3.connect(DB_PATH)
        _local.conn.row_factory = sqlite3.Row
        _local.conn.execute("PRAGMA journal_mode=WAL")
        _local.conn.execute("PRAGMA synchronous=NORMAL")
    return _local.conn


@contextmanager
def get_db():
    """Context manager yielding a database connection."""
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def init_db(force: bool = False):
    """Create tables and indexes. Load POS data if not present."""
    db_path = DB_PATH
    if force and os.path.exists(db_path):
        os.remove(db_path)

    with get_db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY,
                store_id TEXT NOT NULL,
                camera_id TEXT NOT NULL,
                visitor_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                zone_id TEXT,
                dwell_ms INTEGER DEFAULT 0,
                is_staff INTEGER DEFAULT 0,
                confidence REAL DEFAULT 0.0,
                metadata TEXT DEFAULT '{}',
                ingested_at TEXT DEFAULT (datetime('now'))
            );

            CREATE INDEX IF NOT EXISTS idx_events_store_ts
                ON events(store_id, timestamp);
            CREATE INDEX IF NOT EXISTS idx_events_visitor
                ON events(visitor_id);
            CREATE INDEX IF NOT EXISTS idx_events_type
                ON events(event_type);

            CREATE TABLE IF NOT EXISTS pos_transactions (
                transaction_id TEXT PRIMARY KEY,
                store_id TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                basket_value_inr REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                store_id TEXT NOT NULL,
                visitor_id TEXT NOT NULL,
                entry_ts TEXT,
                exit_ts TEXT,
                has_purchase INTEGER DEFAULT 0,
                zone_visits TEXT DEFAULT '[]',
                entry_count INTEGER DEFAULT 1
            );

            CREATE INDEX IF NOT EXISTS idx_sessions_store
                ON sessions(store_id);
        """)

        # Load POS data if empty
        existing = conn.execute("SELECT COUNT(*) FROM pos_transactions").fetchone()[0]
        if existing == 0:
            pos_path = os.environ.get(
                "POS_PATH",
                os.path.join(os.path.dirname(__file__), "..", "data", "pos_transactions.csv")
            )
            if os.path.exists(pos_path):
                df = pd.read_csv(pos_path)
                df.to_sql("pos_transactions", conn, if_exists="append", index=False)
                print(f"Loaded {len(df)} POS transactions")

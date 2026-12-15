"""
Local SQLite Store-and-Forward Buffer for Edge Nodes.
Queues derived outputs and model-update uploads when uplink is partitioned/down,
and replays them idempotently on reconnect with zero data loss.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import threading
from typing import Literal
import numpy as np


EventType = Literal["edge_output", "model_update", "heartbeat"]


@dataclass(frozen=True)
class BufferedEvent:
    """Single persisted outbound event awaiting uplink delivery."""

    row_id: int
    idempotency_key: str
    event_type: EventType
    topic: str
    payload_json: str
    created_at: str


class LocalSQLiteBuffer:
    """Thread-safe local SQLite store-and-forward queue."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS outbound_queue (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    idempotency_key TEXT UNIQUE NOT NULL,
                    event_type TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    delivered INTEGER NOT NULL DEFAULT 0,
                    delivered_at TEXT
                );
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_outbound_pending ON outbound_queue (delivered, id);"
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS fl_training_samples (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    features_json TEXT NOT NULL,
                    label REAL NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def enqueue(
        self,
        *,
        idempotency_key: str,
        event_type: EventType,
        topic: str,
        payload_json: str,
    ) -> bool:
        """
        Insert event into SQLite buffer.
        Returns True if newly inserted, False if duplicate idempotency_key already existed.
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT OR IGNORE INTO outbound_queue
                    (idempotency_key, event_type, topic, payload_json, created_at, delivered)
                VALUES (?, ?, ?, ?, ?, 0);
                """,
                (idempotency_key, event_type, topic, payload_json, now_iso),
            )
            self._conn.commit()
            return cur.rowcount == 1

    def fetch_pending(self, limit: int = 100) -> list[BufferedEvent]:
        """Fetch oldest undelivered events in FIFO order."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, idempotency_key, event_type, topic, payload_json, created_at
                FROM outbound_queue
                WHERE delivered = 0
                ORDER BY id ASC
                LIMIT ?;
                """,
                (limit,),
            ).fetchall()
        return [
            BufferedEvent(
                row_id=int(r[0]),
                idempotency_key=str(r[1]),
                event_type=str(r[2]),  # type: ignore[arg-type]
                topic=str(r[3]),
                payload_json=str(r[4]),
                created_at=str(r[5]),
            )
            for r in rows
        ]

    def mark_delivered(self, row_ids: list[int]) -> int:
        """Mark buffered events as delivered after confirmed uplink publish."""
        if not row_ids:
            return 0
        now_iso = datetime.now(timezone.utc).isoformat()
        placeholders = ",".join("?" for _ in row_ids)
        with self._lock:
            cur = self._conn.execute(
                f"""
                UPDATE outbound_queue
                SET delivered = 1, delivered_at = ?
                WHERE id IN ({placeholders}) AND delivered = 0;
                """,
                [now_iso, *row_ids],
            )
            self._conn.commit()
            return cur.rowcount

    def pending_count(self, event_type: EventType | None = None) -> int:
        """Return count of events still waiting for uplink delivery."""
        with self._lock:
            if event_type is None:
                row = self._conn.execute(
                    "SELECT COUNT(*) FROM outbound_queue WHERE delivered = 0;"
                ).fetchone()
            else:
                row = self._conn.execute(
                    "SELECT COUNT(*) FROM outbound_queue WHERE delivered = 0 AND event_type = ?;",
                    (event_type,),
                ).fetchone()
        return int(row[0]) if row else 0

    def delivered_count(self) -> int:
        """Return count of events successfully delivered."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM outbound_queue WHERE delivered = 1;"
            ).fetchone()
        return int(row[0]) if row else 0

    def record_training_sample(self, features: list[float] | np.ndarray, label: float) -> None:
        """Persist extracted local feature vector & label in SQLite for Flower client training."""
        vec_list = [float(v) for v in features]
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            self._conn.execute(
                "INSERT INTO fl_training_samples (features_json, label, created_at) VALUES (?, ?, ?);",
                (json.dumps(vec_list), float(label), now_iso),
            )
            self._conn.commit()

    def training_sample_count(self) -> int:
        with self._lock:
            row = self._conn.execute("SELECT COUNT(*) FROM fl_training_samples;").fetchone()
        return int(row[0]) if row else 0

    def load_training_samples(
        self,
        *,
        limit: int = 1000,
        binary_labels: bool = True,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Load local feature matrix X and label vector y from SQLite."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT features_json, label
                FROM fl_training_samples
                ORDER BY id DESC
                LIMIT ?;
                """,
                (limit,),
            ).fetchall()
        if not rows:
            return np.empty((0, 0), dtype=np.float32), np.empty((0,), dtype=np.int64 if binary_labels else np.float32)
        xs = [json.loads(r[0]) for r in rows]
        ys = [r[1] for r in rows]
        y_dtype = np.int64 if binary_labels else np.float32
        return np.asarray(xs, dtype=np.float32), np.asarray(ys, dtype=y_dtype)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

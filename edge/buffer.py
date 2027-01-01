"""
Local SQLite Store-and-Forward Buffer for Edge Nodes.
Queues derived outputs and model-update uploads when uplink is partitioned/down,
and replays them idempotently on reconnect with zero data loss.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from typing import Literal
import numpy as np

from .energy_raw import DecodedEnergyRawV1
from .industrial_contract import INDUSTRIAL_FEATURE_DIM

EventType = Literal["edge_output", "model_update", "heartbeat"]
IndustrialBootStatus = Literal["first", "active", "new", "retired"]


@dataclass(frozen=True)
class BufferedEvent:
    """Single persisted outbound event awaiting uplink delivery."""

    row_id: int
    idempotency_key: str
    event_type: EventType
    topic: str
    payload_json: str
    created_at: str


@dataclass(frozen=True)
class PendingIndustrialObservation:
    """Validated raw-v2 observation retained locally until explicitly handled."""

    observation_id: str
    node_id: str
    device_id: str
    boot_id: str
    block_seq: int
    received_at: str
    capture_start_mono_us_est: int
    features: tuple[float, ...]
    quality_metadata: dict[str, object]
    created_at: str


@dataclass(frozen=True)
class StoredEnergyRawV1Observation:
    """One validated INA219 observation retained outside inference and FL."""

    observation_id: str
    node_id: str
    device_id: str
    boot_id: str
    sequence_number: int
    capture_timestamp: str
    bus_voltage_v: float | None
    shunt_voltage_mv: float | None
    current_a: float | None
    power_w: float | None
    relay_1_state: bool
    relay_2_state: bool
    measurement_valid: bool
    is_simulated: bool
    received_at: str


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
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS industrial_boot_history (
                    device_id TEXT NOT NULL,
                    boot_id TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    PRIMARY KEY (device_id, boot_id)
                );
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS industrial_active_boots (
                    device_id TEXT PRIMARY KEY,
                    boot_id TEXT NOT NULL
                );
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS industrial_pending_observations (
                    observation_id TEXT PRIMARY KEY,
                    node_id TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    boot_id TEXT NOT NULL,
                    block_seq INTEGER NOT NULL,
                    received_at TEXT NOT NULL,
                    capture_start_mono_us_est INTEGER NOT NULL,
                    features_json TEXT NOT NULL,
                    quality_metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE (node_id, device_id, boot_id, block_seq)
                );
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS energy_raw_v1_observations (
                    observation_id TEXT PRIMARY KEY,
                    node_id TEXT NOT NULL,
                    device_id TEXT NOT NULL,
                    boot_id TEXT NOT NULL,
                    sequence_number INTEGER NOT NULL,
                    capture_timestamp TEXT NOT NULL,
                    bus_voltage_v REAL,
                    shunt_voltage_mv REAL,
                    current_a REAL,
                    power_w REAL,
                    relay_1_state INTEGER NOT NULL,
                    relay_2_state INTEGER NOT NULL,
                    measurement_valid INTEGER NOT NULL,
                    is_simulated INTEGER NOT NULL,
                    received_at TEXT NOT NULL,
                    UNIQUE (node_id, device_id, boot_id, sequence_number)
                );
                """
            )
            self._conn.commit()

    def record_energy_raw_v1_observation(
        self,
        observation: DecodedEnergyRawV1,
        *,
        received_at: datetime | None = None,
    ) -> tuple[str, bool]:
        """Persist one validated raw-v1 observation without inference or FL."""
        receive_time = received_at or datetime.now(timezone.utc)
        if receive_time.tzinfo is None:
            receive_time = receive_time.replace(tzinfo=timezone.utc)
        else:
            receive_time = receive_time.astimezone(timezone.utc)

        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT OR IGNORE INTO energy_raw_v1_observations (
                    observation_id, node_id, device_id, boot_id, sequence_number,
                    capture_timestamp, bus_voltage_v, shunt_voltage_mv, current_a,
                    power_w, relay_1_state, relay_2_state, measurement_valid,
                    is_simulated, received_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    observation.observation_id,
                    observation.node_id,
                    observation.device_id,
                    observation.boot_id,
                    observation.sequence_number,
                    observation.capture_timestamp.isoformat(),
                    observation.bus_voltage_v,
                    observation.shunt_voltage_mv,
                    observation.current_a,
                    observation.power_w,
                    int(observation.relay_1_state),
                    int(observation.relay_2_state),
                    int(observation.measurement_valid),
                    int(observation.is_simulated),
                    receive_time.isoformat(),
                ),
            )
            self._conn.commit()
        return observation.observation_id, cursor.rowcount == 1

    def fetch_energy_raw_v1_observations(
        self, limit: int = 100
    ) -> list[StoredEnergyRawV1Observation]:
        """Read locally stored Energy hardware observations in receive order."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT observation_id, node_id, device_id, boot_id, sequence_number,
                       capture_timestamp, bus_voltage_v, shunt_voltage_mv, current_a,
                       power_w, relay_1_state, relay_2_state, measurement_valid,
                       is_simulated, received_at
                FROM energy_raw_v1_observations
                ORDER BY received_at, observation_id
                LIMIT ?;
                """,
                (limit,),
            ).fetchall()
        return [
            StoredEnergyRawV1Observation(
                observation_id=str(row[0]),
                node_id=str(row[1]),
                device_id=str(row[2]),
                boot_id=str(row[3]),
                sequence_number=int(row[4]),
                capture_timestamp=str(row[5]),
                bus_voltage_v=float(row[6]) if row[6] is not None else None,
                shunt_voltage_mv=float(row[7]) if row[7] is not None else None,
                current_a=float(row[8]) if row[8] is not None else None,
                power_w=float(row[9]) if row[9] is not None else None,
                relay_1_state=bool(row[10]),
                relay_2_state=bool(row[11]),
                measurement_valid=bool(row[12]),
                is_simulated=bool(row[13]),
                received_at=str(row[14]),
            )
            for row in rows
        ]

    def energy_raw_v1_observation_count(self) -> int:
        """Return the number of distinct Energy raw-v1 observations stored locally."""
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM energy_raw_v1_observations;"
            ).fetchone()
        return int(row[0]) if row else 0

    @staticmethod
    def industrial_observation_id(
        node_id: str, device_id: str, boot_id: str, block_seq: int
    ) -> str:
        """Return a stable identity for one firmware block across process restarts."""
        identity = "\0".join((node_id, device_id, boot_id, str(block_seq)))
        return hashlib.sha256(identity.encode("utf-8")).hexdigest()

    def has_industrial_observation(
        self, node_id: str, device_id: str, boot_id: str, block_seq: int
    ) -> bool:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT 1 FROM industrial_pending_observations
                WHERE node_id = ? AND device_id = ? AND boot_id = ? AND block_seq = ?;
                """,
                (node_id, device_id, boot_id, block_seq),
            ).fetchone()
        return row is not None

    def record_industrial_observation(
        self,
        *,
        node_id: str,
        device_id: str,
        boot_id: str,
        block_seq: int,
        received_at: str,
        capture_start_mono_us_est: int,
        features: np.ndarray,
        quality_metadata: dict[str, object],
    ) -> tuple[str, bool]:
        """Persist a validated Industrial block without adding labels or predictions."""
        feature_values = np.asarray(features, dtype=np.float64)
        if feature_values.shape != (INDUSTRIAL_FEATURE_DIM,):
            raise ValueError(
                f"Industrial observations require {INDUSTRIAL_FEATURE_DIM} features"
            )
        if not np.isfinite(feature_values).all():
            raise ValueError("Industrial observation features must be finite")
        if block_seq < 0 or capture_start_mono_us_est < 0:
            raise ValueError("Industrial observation sequence and timestamp must be non-negative")

        observation_id = self.industrial_observation_id(
            node_id, device_id, boot_id, block_seq
        )
        feature_json = json.dumps(feature_values.tolist(), allow_nan=False)
        quality_json = json.dumps(quality_metadata, allow_nan=False, sort_keys=True)
        created_at = datetime.now(timezone.utc).isoformat()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT OR IGNORE INTO industrial_pending_observations (
                    observation_id, node_id, device_id, boot_id, block_seq,
                    received_at, capture_start_mono_us_est, features_json,
                    quality_metadata_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    observation_id,
                    node_id,
                    device_id,
                    boot_id,
                    block_seq,
                    received_at,
                    capture_start_mono_us_est,
                    feature_json,
                    quality_json,
                    created_at,
                ),
            )
            self._conn.commit()
        return observation_id, cur.rowcount == 1

    def fetch_pending_industrial_observations(
        self, limit: int = 100
    ) -> list[PendingIndustrialObservation]:
        """Read pending hardware observations; this does not replay them into inference."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT observation_id, node_id, device_id, boot_id, block_seq,
                       received_at, capture_start_mono_us_est, features_json,
                       quality_metadata_json, created_at
                FROM industrial_pending_observations
                ORDER BY created_at, observation_id
                LIMIT ?;
                """,
                (limit,),
            ).fetchall()
        return [
            PendingIndustrialObservation(
                observation_id=str(row[0]),
                node_id=str(row[1]),
                device_id=str(row[2]),
                boot_id=str(row[3]),
                block_seq=int(row[4]),
                received_at=str(row[5]),
                capture_start_mono_us_est=int(row[6]),
                features=tuple(float(value) for value in json.loads(row[7])),
                quality_metadata=json.loads(row[8]),
                created_at=str(row[9]),
            )
            for row in rows
        ]

    def pending_industrial_observation_count(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) FROM industrial_pending_observations;"
            ).fetchone()
        return int(row[0]) if row else 0

    def add_industrial_sequence_gap(
        self,
        *,
        node_id: str,
        device_id: str,
        boot_id: str,
        block_seq: int,
        missing_blocks: int,
        features: np.ndarray,
    ) -> None:
        """Update quality metadata when a pending sequence gap becomes final."""
        if missing_blocks <= 0:
            return
        feature_values = np.asarray(features, dtype=np.float64)
        if feature_values.shape != (INDUSTRIAL_FEATURE_DIM,):
            raise ValueError(
                f"Industrial observations require {INDUSTRIAL_FEATURE_DIM} features"
            )
        if not np.isfinite(feature_values).all():
            raise ValueError("Industrial observation features must be finite")
        with self._lock:
            row = self._conn.execute(
                """
                SELECT quality_metadata_json FROM industrial_pending_observations
                WHERE node_id = ? AND device_id = ? AND boot_id = ? AND block_seq = ?;
                """,
                (node_id, device_id, boot_id, block_seq),
            ).fetchone()
            if row is None:
                return
            metadata = json.loads(row[0])
            prior_count = metadata.get("sequence_gap_before", 0)
            if type(prior_count) is not int or prior_count < 0:
                prior_count = 0
            metadata["sequence_gap_before"] = prior_count + missing_blocks
            metadata["quality_flag"] = "sensor_dropout"
            self._conn.execute(
                """
                UPDATE industrial_pending_observations
                SET features_json = ?, quality_metadata_json = ?
                WHERE node_id = ? AND device_id = ? AND boot_id = ? AND block_seq = ?;
                """,
                (
                    json.dumps(feature_values.tolist(), allow_nan=False),
                    json.dumps(metadata, allow_nan=False, sort_keys=True),
                    node_id,
                    device_id,
                    boot_id,
                    block_seq,
                ),
            )
            self._conn.commit()

    def classify_industrial_boot_id(
        self, device_id: str, boot_id: str
    ) -> tuple[IndustrialBootStatus, str | None]:
        """Persist and classify a boot ID without evicting previously seen IDs."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            active_row = self._conn.execute(
                "SELECT boot_id FROM industrial_active_boots WHERE device_id = ?;",
                (device_id,),
            ).fetchone()
            active_boot_id = str(active_row[0]) if active_row else None
            if active_boot_id == boot_id:
                return "active", active_boot_id

            seen_row = self._conn.execute(
                """
                SELECT 1 FROM industrial_boot_history
                WHERE device_id = ? AND boot_id = ?;
                """,
                (device_id, boot_id),
            ).fetchone()
            if seen_row:
                return "retired", active_boot_id

            self._conn.execute(
                """
                INSERT INTO industrial_boot_history (device_id, boot_id, first_seen_at)
                VALUES (?, ?, ?);
                """,
                (device_id, boot_id, now_iso),
            )
            if active_boot_id is None:
                self._conn.execute(
                    """
                    INSERT INTO industrial_active_boots (device_id, boot_id)
                    VALUES (?, ?);
                    """,
                    (device_id, boot_id),
                )
                status: IndustrialBootStatus = "first"
            else:
                self._conn.execute(
                    """
                    UPDATE industrial_active_boots SET boot_id = ?
                    WHERE device_id = ?;
                    """,
                    (boot_id, device_id),
                )
                status = "new"
            self._conn.commit()
            return status, active_boot_id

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

"""Tests for Industrial ESP32 raw-v2 decoding and edge ingestion."""

from collections import deque
from datetime import datetime, timedelta, timezone
import base64
import hashlib
import json
import sqlite3
from typing import Any, Callable

import numpy as np
import pytest

from edge.buffer import LocalSQLiteBuffer
from edge.features import INDUSTRIAL_FEATURE_DIM, extract_industrial_features
from edge.inference import ModelNotFoundError
import edge.node as edge_node_module
from edge.industrial_raw import (
    IndustrialRawV2Error,
    decode_industrial_raw_v2,
    industrial_raw_v2_subscription_topic,
)
from edge.node import EdgeNodeAgent
from sensors.config import load_platform_config
from sensors.schemas import SensorReading
from src.fl_pipeline.industrial_fl import (
    IndustrialTrainingDataUnavailable,
    build_industrial_training_features,
)


NODE_ID = "IND-AMR-TEX01"
DEVICE_ID = "ESP32-IND-01"
TOPIC = f"urjasetu/industrial/{NODE_ID}/{DEVICE_ID}/raw/v2"


def _raw_block_payload(
    *,
    temperature_valid: bool = True,
    rpm_valid: bool = True,
    temperature_c: float = 55.0,
    temperature_age_ms: int = 200,
    rpm: float = 1500.0,
    rpm_age_ms: int = 20,
    block_seq: int = 7,
    capture_start_mono_us_est: int = 123456,
    boot_id: str = "A1B2C3D4E5F60718",
    additional_frequency_hz: float | None = None,
) -> bytes:
    sample_index = np.arange(1024, dtype=np.float64)
    samples = np.zeros((1024, 3), dtype="<i2")
    x_signal = 1200.0 * np.sin(2.0 * np.pi * 50.0 * sample_index / 1000.0)
    if additional_frequency_hz is not None:
        x_signal += 800.0 * np.sin(
            2.0 * np.pi * additional_frequency_hz * sample_index / 1000.0
        )
    samples[:, 0] = np.rint(x_signal).astype("<i2")
    samples[:, 2] = 8192

    payload = {
        "schema": "industrial.raw.v2",
        "node_id": NODE_ID,
        "device_id": DEVICE_ID,
        "block_seq": block_seq,
        "capture_start_mono_us_est": capture_start_mono_us_est,
        "sample_rate_hz": 1000,
        "sample_period_us": 1000,
        "sample_count": 1024,
        "axis_order": "xyz",
        "accel_range_g": 4,
        "counts_per_g": 8192,
        "encoding": "base64-int16-le-interleaved-xyz",
        "is_simulated": False,
        "provenance": "hardware",
        "boot_id": boot_id,
        "accel_calibration_valid": False,
        "accel_bias_g": [None, None, None],
        "samples_b64": base64.b64encode(samples.tobytes()).decode("ascii"),
        "temperature_valid": temperature_valid,
        "temperature_c": temperature_c if temperature_valid else None,
        "temperature_age_ms": temperature_age_ms if temperature_valid else None,
        "rpm_valid": rpm_valid,
        "rpm": rpm if rpm_valid else None,
        "rpm_age_ms": rpm_age_ms if rpm_valid else None,
        "accepted_tach_pulses": 3,
        "fifo_overflow_total": 0,
        "fifo_read_failures_total": 0,
        "dropped_samples_total": 0,
        "dropped_blocks_total": 0,
        "publish_failures_total": 0,
    }
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def test_raw_v2_decodes_firmware_samples_and_converts_features() -> None:
    received_at = datetime(2026, 1, 2, tzinfo=timezone.utc)
    decoded = decode_industrial_raw_v2(
        TOPIC,
        _raw_block_payload(),
        topic_prefix="urjasetu",
        expected_node_id=NODE_ID,
        received_at=received_at,
    )

    reading = decoded.reading
    assert reading.is_simulated is False
    assert reading.ts == received_at
    assert reading.vertical == "industrial"
    assert reading.metrics["temperature"] == 55.0
    assert reading.metrics["rpm"] == 1500.0
    assert decoded.boot_id == "A1B2C3D4E5F60718"
    assert decoded.block_seq == 7
    raw_metadata = reading.metadata["industrial_raw_v2"]
    assert raw_metadata["capture_start_mono_us_est"] == 123456
    assert raw_metadata["timestamp_semantics"] == "estimated_monotonic"

    expected_axis = (
        np.rint(
            1200.0
            * np.sin(2.0 * np.pi * 50.0 * np.arange(1024) / 1000.0)
        )
        / 8192.0
    )
    expected_rms = float(np.sqrt(np.mean((expected_axis - expected_axis.mean()) ** 2)))
    assert reading.metrics["vibration_rms"] == pytest.approx(expected_rms)
    assert reading.metrics["vibration_std"] > 0
    assert reading.metrics["vibration_max"] > 0
    assert reading.metrics["vibration_kurtosis"] == pytest.approx(1.5, abs=0.02)

    features = extract_industrial_features(deque([reading]))
    training_features = build_industrial_training_features([reading])
    assert features.vector.shape == (INDUSTRIAL_FEATURE_DIM,) == (13,)
    np.testing.assert_array_equal(training_features, features.vector)
    assert features.vector[0] == pytest.approx(expected_rms / 2.0)
    assert features.vector[1] == pytest.approx(
        reading.metrics["vibration_std"] / 2.0
    )
    assert features.vector[2] == pytest.approx(
        reading.metrics["vibration_max"] / 2.0
    )
    assert features.vector[3] == pytest.approx(
        reading.metrics["vibration_kurtosis"] / 3.0
    )
    assert features.vector[4] == pytest.approx(1.0)
    assert features.vector[6] == pytest.approx(1500.0 / 1600.0)
    assert features.vector[8] == pytest.approx(
        features.vector[0] * features.vector[4]
    )
    assert features.vector[9] > 0
    assert features.vector[10] == pytest.approx(
        (51 * 1000.0 / 1024) / 150.0,
        abs=0.01,
    )
    assert features.vector[11] < 0.01
    assert features.dropout_fraction == 0.0


def test_temperature_slope_uses_sensor_age_as_estimated_seconds() -> None:
    received_at = datetime(2026, 1, 2, tzinfo=timezone.utc)
    readings = [
        decode_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                temperature_c=50.0,
                temperature_age_ms=1000,
                block_seq=10,
                capture_start_mono_us_est=10_000_000,
            ),
            topic_prefix="urjasetu",
            expected_node_id=NODE_ID,
            received_at=received_at,
        ).reading,
        decode_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                temperature_c=54.0,
                temperature_age_ms=2000,
                block_seq=11,
                capture_start_mono_us_est=11_000_000,
            ),
            topic_prefix="urjasetu",
            expected_node_id=NODE_ID,
            received_at=received_at + timedelta(seconds=3),
        ).reading,
    ]

    features = extract_industrial_features(deque(readings))
    assert features.vector[5] == pytest.approx(2.0)


def test_raw_v2_spectral_features_are_limited_to_5_to_150_hz() -> None:
    base = decode_industrial_raw_v2(
        TOPIC,
        _raw_block_payload(),
        topic_prefix="urjasetu",
        expected_node_id=NODE_ID,
    ).reading
    with_out_of_band = decode_industrial_raw_v2(
        TOPIC,
        _raw_block_payload(additional_frequency_hz=250.0),
        topic_prefix="urjasetu",
        expected_node_id=NODE_ID,
    ).reading
    with_high_band = decode_industrial_raw_v2(
        TOPIC,
        _raw_block_payload(additional_frequency_hz=100.0),
        topic_prefix="urjasetu",
        expected_node_id=NODE_ID,
    ).reading

    assert with_out_of_band.metrics["vibration_rms"] > base.metrics["vibration_rms"]
    for key in (
        "vibration_spectral_energy",
        "vibration_dominant_bin_ratio",
        "vibration_high_frequency_ratio",
        "vibration_spectral_entropy",
    ):
        assert with_out_of_band.metrics[key] == pytest.approx(base.metrics[key])
    assert with_high_band.metrics["vibration_high_frequency_ratio"] > 0.1


def test_raw_v2_accepts_legacy_boot_id_width() -> None:
    decoded = decode_industrial_raw_v2(
        TOPIC,
        _raw_block_payload(boot_id="A1B2C3D4"),
        topic_prefix="urjasetu",
        expected_node_id=NODE_ID,
    )
    assert decoded.boot_id == "A1B2C3D4"


def test_temperature_slope_uses_sensor_age_and_elapsed_seconds() -> None:
    received_at = datetime(2026, 1, 2, tzinfo=timezone.utc)
    first = decode_industrial_raw_v2(
        TOPIC,
        _raw_block_payload(
            temperature_c=50.0,
            temperature_age_ms=1000,
            block_seq=1,
            capture_start_mono_us_est=1000000,
        ),
        topic_prefix="urjasetu",
        expected_node_id=NODE_ID,
        received_at=received_at,
    ).reading
    second = decode_industrial_raw_v2(
        TOPIC,
        _raw_block_payload(
            temperature_c=54.0,
            temperature_age_ms=0,
            block_seq=2,
            capture_start_mono_us_est=2000000,
        ),
        topic_prefix="urjasetu",
        expected_node_id=NODE_ID,
        received_at=received_at + timedelta(seconds=3),
    ).reading

    features = extract_industrial_features(deque([first, second]))
    assert features.vector[4] == pytest.approx(52.0 / 55.0)
    assert features.vector[5] == pytest.approx(1.0)
    assert features.vector[6] == pytest.approx(1500.0 / 1600.0)


def test_raw_v2_missing_sensors_remain_missing_and_are_counted_as_dropout() -> None:
    decoded = decode_industrial_raw_v2(
        TOPIC,
        _raw_block_payload(temperature_valid=False, rpm_valid=False),
        topic_prefix="urjasetu",
        expected_node_id=NODE_ID,
    )
    reading = decoded.reading

    assert reading.is_simulated is False
    assert reading.metrics["temperature"] is None
    assert reading.metrics["rpm"] is None
    assert reading.quality_flag == "sensor_dropout"

    features = extract_industrial_features(deque([reading]))
    assert features.vector[0] > 0
    assert features.vector[4] == 0
    assert features.vector[6] == 0
    assert features.vector[7] == 1
    assert features.dropout_fraction == 1.0


def test_hardware_training_feature_builder_rejects_simulated_scalar_data() -> None:
    simulated = SensorReading(
        node_id=NODE_ID,
        vertical="industrial",
        device_id=DEVICE_ID,
        metrics={"vibration_rms": 1.0, "temperature": 55.0, "rpm": 1500.0},
        is_simulated=True,
    )
    with pytest.raises(IndustrialTrainingDataUnavailable, match="raw-v2 waveform"):
        build_industrial_training_features([simulated])


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (lambda data: data.pop("samples_b64"), "Missing required field"),
        (lambda data: data.update(samples_b64="%%%"), "valid base64"),
        (lambda data: data.update(sample_period_us=2000), "sample rate/period"),
        (lambda data: data.update(capture_start_mono_us_est=-1), "integer"),
        (lambda data: data.update(temperature_valid=False), "must be null"),
    ],
)
def test_raw_v2_rejects_malformed_or_inconsistent_payloads(
    mutation: Callable[[dict[str, Any]], Any],
    message: str,
) -> None:
    payload = json.loads(_raw_block_payload())
    mutation(payload)

    with pytest.raises(IndustrialRawV2Error, match=message):
        decode_industrial_raw_v2(
            TOPIC,
            json.dumps(payload).encode("utf-8"),
            topic_prefix="urjasetu",
            expected_node_id=NODE_ID,
        )


def test_raw_v2_subscription_filter_and_edge_ingestion(
    tmp_path,
) -> None:
    assert industrial_raw_v2_subscription_topic("urjasetu", NODE_ID) == (
        f"urjasetu/industrial/{NODE_ID}/+/raw/v2"
    )

    class TestEngine:
        model_version = "raw-v2-test"
        backend_name = "test"

        def __init__(self) -> None:
            self.calls = 0
            self.vectors: list[np.ndarray] = []

        def predict_proba(self, features: np.ndarray) -> tuple[float, float]:
            assert features.shape == (INDUSTRIAL_FEATURE_DIM,)
            self.calls += 1
            self.vectors.append(features.copy())
            return 0.1, 0.25

    cfg = load_platform_config()
    engine = TestEngine()
    buffer = LocalSQLiteBuffer(tmp_path / "raw-v2.db")
    agent = EdgeNodeAgent(
        NODE_ID,
        config=cfg,
        engine=engine,
        buffer=buffer,
    )
    try:
        output = agent.process_industrial_raw_v2(TOPIC, _raw_block_payload())
        assert output is not None
        assert output.is_simulated is False
        assert buffer.pending_count() == 1

        duplicate = agent.process_industrial_raw_v2(TOPIC, _raw_block_payload())
        assert duplicate is None
        assert engine.calls == 1
        assert buffer.pending_count() == 1
    finally:
        agent.close()


def test_industrial_agent_starts_ingestion_only_when_model_is_missing(
    tmp_path, monkeypatch
) -> None:
    cfg = load_platform_config()
    cfg.edge.sqlite_dir = str(tmp_path)

    def missing_model(*args: Any, **kwargs: Any) -> Any:
        database_path = tmp_path / f"{NODE_ID}.db"
        assert database_path.exists()
        with sqlite3.connect(database_path) as connection:
            assert connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name = 'industrial_pending_observations'"
            ).fetchone()
        raise ModelNotFoundError("Industrial model not installed")

    monkeypatch.setattr(edge_node_module, "load_vertical_engine", missing_model)
    agent = EdgeNodeAgent(NODE_ID, config=cfg)
    try:
        assert agent.engine is None
        heartbeat = agent.build_heartbeat()
        assert heartbeat.inference_status == "unavailable"
        assert heartbeat.model_version == "unavailable"

        result = agent.process_industrial_raw_v2(TOPIC, _raw_block_payload())
        assert result is not None
        assert result.inference_status == "unavailable"
        assert result.stored is True
        assert agent.buffer.pending_industrial_observation_count() == 1
        assert agent.buffer.pending_count() == 0
        assert agent.buffer.training_sample_count() == 0
        heartbeat = agent.build_heartbeat()
        assert heartbeat.queue_depth == 0
        assert heartbeat.industrial_observation_count == 1
    finally:
        agent.close()


def test_missing_resolved_industrial_model_allows_ingestion_only_startup(
    tmp_path,
) -> None:
    cfg = load_platform_config()
    cfg.edge.sqlite_dir = str(tmp_path / "sqlite")
    cfg.edge.models_dir = str(tmp_path / "models")
    agent = EdgeNodeAgent(NODE_ID, config=cfg)
    try:
        assert agent.engine is None
        assert agent.build_heartbeat().inference_status == "unavailable"
    finally:
        agent.close()


def test_industrial_observation_persists_identity_and_ignores_restart_duplicate(
    tmp_path, monkeypatch
) -> None:
    class TestEngine:
        model_version = "industrial-test-model"
        backend_name = "test"

        def __init__(self) -> None:
            self.calls = 0

        def predict_proba(self, features: np.ndarray) -> tuple[float, float]:
            self.calls += 1
            return 0.1, 0.2

    cfg = load_platform_config()
    database_path = tmp_path / "industrial-observations.db"

    def missing_model(*args: Any, **kwargs: Any) -> Any:
        raise ModelNotFoundError("Industrial model not installed")

    monkeypatch.setattr(edge_node_module, "load_vertical_engine", missing_model)
    payload = _raw_block_payload(block_seq=23)
    agent = EdgeNodeAgent(
        NODE_ID,
        config=cfg,
        buffer=LocalSQLiteBuffer(database_path),
    )
    try:
        first = agent.process_industrial_raw_v2(TOPIC, payload)
        assert first is not None and first.stored
        observation_id = first.observation_id
    finally:
        agent.close()

    restarted = EdgeNodeAgent(
        NODE_ID,
        config=cfg,
        buffer=LocalSQLiteBuffer(database_path),
    )
    try:
        duplicate = restarted.process_industrial_raw_v2(TOPIC, payload)
        assert duplicate is not None
        assert duplicate.observation_id == observation_id
        assert duplicate.stored is False
        assert restarted.buffer.pending_industrial_observation_count() == 1
        observation = restarted.buffer.fetch_pending_industrial_observations()[0]
        assert observation.node_id == NODE_ID
        assert observation.device_id == DEVICE_ID
        assert observation.boot_id == "A1B2C3D4E5F60718"
        assert observation.block_seq == 23
        assert len(observation.features) == INDUSTRIAL_FEATURE_DIM
        assert observation.quality_metadata["temperature_valid"] is True
        assert observation.quality_metadata["rpm_valid"] is True
        heartbeat = restarted.build_heartbeat()
        assert heartbeat.queue_depth == 0
        assert heartbeat.industrial_observation_count == 1
    finally:
        restarted.close()

    engine = TestEngine()
    inference_ready = EdgeNodeAgent(
        NODE_ID,
        config=cfg,
        engine=engine,
        buffer=LocalSQLiteBuffer(database_path),
    )
    try:
        assert inference_ready.process_industrial_raw_v2(TOPIC, payload) is None
        assert engine.calls == 0
        assert inference_ready.buffer.pending_industrial_observation_count() == 1
    finally:
        inference_ready.close()


def test_industrial_agent_keeps_inference_ready_when_model_load_succeeds(
    tmp_path, monkeypatch
) -> None:
    class TestEngine:
        model_version = "industrial-test-model"
        backend_name = "test"

        def predict_proba(self, features: np.ndarray) -> tuple[float, float]:
            assert features.shape == (INDUSTRIAL_FEATURE_DIM,)
            return 0.1, 0.2

    cfg = load_platform_config()
    engine = TestEngine()
    monkeypatch.setattr(
        edge_node_module,
        "load_vertical_engine",
        lambda *args, **kwargs: engine,
    )
    agent = EdgeNodeAgent(
        NODE_ID,
        config=cfg,
        buffer=LocalSQLiteBuffer(tmp_path / "ready-model.db"),
    )
    try:
        assert agent.engine is engine
        assert agent.build_heartbeat().inference_status == "available"
        result = agent.process_industrial_raw_v2(TOPIC, _raw_block_payload())
        assert result is not None
        assert not hasattr(result, "stored")
    finally:
        agent.close()


def test_industrial_invalid_model_errors_remain_fatal(tmp_path, monkeypatch) -> None:
    cfg = load_platform_config()
    cfg.edge.sqlite_dir = str(tmp_path)

    def invalid_model(*args: Any, **kwargs: Any) -> Any:
        raise ValueError("Industrial model input dimension is invalid")

    monkeypatch.setattr(edge_node_module, "load_vertical_engine", invalid_model)
    with pytest.raises(ValueError, match="input dimension"):
        EdgeNodeAgent(NODE_ID, config=cfg)


def test_non_model_file_not_found_errors_do_not_enable_ingestion_only(
    tmp_path, monkeypatch
) -> None:
    cfg = load_platform_config()
    cfg.edge.sqlite_dir = str(tmp_path)

    def unrelated_missing_file(*args: Any, **kwargs: Any) -> Any:
        raise FileNotFoundError("Required configuration file missing")

    monkeypatch.setattr(
        edge_node_module, "load_vertical_engine", unrelated_missing_file
    )
    with pytest.raises(FileNotFoundError, match="configuration file"):
        EdgeNodeAgent(NODE_ID, config=cfg)


def test_industrial_hot_swap_requires_the_13_feature_contract(
    tmp_path, monkeypatch
) -> None:
    cfg = load_platform_config()

    def missing_model(*args: Any, **kwargs: Any) -> Any:
        raise ModelNotFoundError("Industrial model not installed")

    class CheckedEngine:
        model_version = "industrial-v2"
        backend_name = "test"

        def __init__(
            self,
            *,
            model_path: Any,
            model_version: str,
            intra_op_threads: int,
            expected_input_dim: int,
        ) -> None:
            assert expected_input_dim == INDUSTRIAL_FEATURE_DIM == 13
            self.model_version = model_version

        def predict_proba(self, features: np.ndarray) -> tuple[float, float]:
            assert features.shape == (INDUSTRIAL_FEATURE_DIM,)
            return 0.1, 0.2

    monkeypatch.setattr(edge_node_module, "load_vertical_engine", missing_model)
    monkeypatch.setattr(edge_node_module, "OnnxInferenceEngine", CheckedEngine)
    model_path = tmp_path / "checked-industrial.onnx"
    model_path.write_bytes(b"test placeholder")
    agent = EdgeNodeAgent(
        NODE_ID,
        config=cfg,
        buffer=LocalSQLiteBuffer(tmp_path / "hot-swap.db"),
    )
    try:
        assert agent.engine is None
        assert agent.hot_swap_model(
            onnx_path=model_path,
            expected_sha256=hashlib.sha256(model_path.read_bytes()).hexdigest(),
            fl_round=1,
            model_version="industrial-v2",
        )
        assert agent.build_heartbeat().inference_status == "available"
        result = agent.process_industrial_raw_v2(TOPIC, _raw_block_payload())
        assert result is not None
        assert result.window_samples == 1
        assert agent.buffer.pending_industrial_observation_count() == 0
    finally:
        agent.close()


def test_industrial_hot_swap_preserves_pending_gap_quality_metadata(
    tmp_path, monkeypatch
) -> None:
    class ActivatedEngine:
        model_version = "industrial-v2"
        backend_name = "test"

        def __init__(
            self,
            *,
            model_path: Any,
            model_version: str,
            intra_op_threads: int,
            expected_input_dim: int,
        ) -> None:
            assert expected_input_dim == INDUSTRIAL_FEATURE_DIM
            self.model_version = model_version

        def predict_proba(self, features: np.ndarray) -> tuple[float, float]:
            assert features.shape == (INDUSTRIAL_FEATURE_DIM,)
            return 0.1, 0.2

    cfg = load_platform_config()
    clock = {"now": 400.0}
    monkeypatch.setattr(
        edge_node_module, "_monotonic_seconds", lambda: clock["now"]
    )

    def missing_model(*args: Any, **kwargs: Any) -> Any:
        raise ModelNotFoundError("Industrial model not installed")

    monkeypatch.setattr(edge_node_module, "load_vertical_engine", missing_model)
    monkeypatch.setattr(edge_node_module, "OnnxInferenceEngine", ActivatedEngine)
    buffer = LocalSQLiteBuffer(tmp_path / "hot-swap-pending-gap.db")
    agent = EdgeNodeAgent(NODE_ID, config=cfg, buffer=buffer)
    model_path = tmp_path / "industrial-v2.onnx"
    model_path.write_bytes(b"test model placeholder")
    try:
        for block_seq in (10, 13):
            agent.process_industrial_raw_v2(
                TOPIC,
                _raw_block_payload(
                    block_seq=block_seq,
                    capture_start_mono_us_est=block_seq * 1_000_000,
                ),
            )

        session_key = (DEVICE_ID, "A1B2C3D4E5F60718")
        before_activation = {
            item.block_seq: item
            for item in buffer.fetch_pending_industrial_observations()
        }
        assert before_activation[13].quality_metadata["sequence_gap_before"] == 0
        assert agent._raw_sequence_sessions[session_key].pending_gaps

        assert agent.hot_swap_model(
            onnx_path=model_path,
            expected_sha256=hashlib.sha256(model_path.read_bytes()).hexdigest(),
            fl_round=1,
            model_version="industrial-v2",
        )
        assert agent._windows == {}
        assert session_key in agent._industrial_gap_windows

        clock["now"] += (
            edge_node_module.RAW_SEQUENCE_REORDER_GRACE_SECONDS + 0.1
        )
        assert agent.flush_expired_industrial_sequence_gaps() == 2
        after_finalization = {
            item.block_seq: item
            for item in buffer.fetch_pending_industrial_observations()
        }
        assert after_finalization[13].quality_metadata["sequence_gap_before"] == 2
        assert after_finalization[13].quality_metadata["quality_flag"] == "sensor_dropout"
        assert after_finalization[13].features[7] == pytest.approx(2.0 / 4.0)
        assert session_key not in agent._industrial_gap_windows

        result = agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=14,
                capture_start_mono_us_est=14_000_000,
            ),
        )
        assert result is not None
        assert result.window_samples == 1
    finally:
        agent.close()


def test_raw_v2_delayed_blocks_do_not_create_gaps_or_restarts(
    tmp_path, monkeypatch
) -> None:
    class RecordingEngine:
        model_version = "raw-v2-test"
        backend_name = "test"

        def __init__(self) -> None:
            self.vectors: list[np.ndarray] = []

        def predict_proba(self, features: np.ndarray) -> tuple[float, float]:
            self.vectors.append(features.copy())
            return 0.1, 0.25

    cfg = load_platform_config()
    engine = RecordingEngine()
    clock = {"now": 100.0}
    monkeypatch.setattr(
        edge_node_module, "_monotonic_seconds", lambda: clock["now"]
    )
    agent = EdgeNodeAgent(
        NODE_ID,
        config=cfg,
        engine=engine,
        buffer=LocalSQLiteBuffer(tmp_path / "sequence.db"),
    )
    try:
        assert agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=10,
                capture_start_mono_us_est=10_000_000,
            ),
        )
        later_output = agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=13,
                capture_start_mono_us_est=13_000_000,
            ),
        )
        assert later_output is not None
        assert later_output.quality_status == "ok"

        delayed_output = agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=11,
                capture_start_mono_us_est=11_000_000,
            ),
        )
        assert delayed_output is not None
        assert delayed_output.quality_status == "ok"
        assert agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=12,
                capture_start_mono_us_est=12_000_000,
            ),
        )

        window = agent._windows[f"{DEVICE_ID}:industrial.raw.v2:0"]
        assert len(window) == 4
        assert all(
            reading.metadata["industrial_raw_v2"]["session_epoch"] == 0
            and reading.metadata["industrial_raw_v2"]["sequence_gap_before"] == 0
            and not reading.metadata["industrial_raw_v2"]["sequence_reset_detected"]
            for reading in window
        )
        assert engine.vectors[-1][7] == pytest.approx(0.0)
        calls_before_duplicate = len(engine.vectors)
        assert agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=11,
                capture_start_mono_us_est=11_000_000,
            ),
        ) is None
        assert len(engine.vectors) == calls_before_duplicate
    finally:
        agent.close()


def test_raw_v2_missing_sequences_are_counted_after_reorder_grace(
    tmp_path, monkeypatch
) -> None:
    class RecordingEngine:
        model_version = "raw-v2-test"
        backend_name = "test"

        def __init__(self) -> None:
            self.vectors: list[np.ndarray] = []

        def predict_proba(self, features: np.ndarray) -> tuple[float, float]:
            self.vectors.append(features.copy())
            return 0.1, 0.25

    cfg = load_platform_config()
    engine = RecordingEngine()
    clock = {"now": 100.0}
    monkeypatch.setattr(
        edge_node_module, "_monotonic_seconds", lambda: clock["now"]
    )
    agent = EdgeNodeAgent(
        NODE_ID,
        config=cfg,
        engine=engine,
        buffer=LocalSQLiteBuffer(tmp_path / "missing-sequence.db"),
    )
    try:
        agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=10,
                capture_start_mono_us_est=10_000_000,
            ),
        )
        agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=13,
                capture_start_mono_us_est=13_000_000,
            ),
        )
        clock["now"] += (
            edge_node_module.RAW_SEQUENCE_REORDER_GRACE_SECONDS + 0.1
        )
        gap_output = agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=14,
                capture_start_mono_us_est=14_000_000,
            ),
        )

        assert gap_output is not None
        assert gap_output.quality_status == "sensor_dropout"
        assert engine.vectors[-1][7] == pytest.approx(2.0 / 5.0)
        window = agent._windows[f"{DEVICE_ID}:industrial.raw.v2:0"]
        assert window[-2].metadata["industrial_raw_v2"]["sequence_gap_before"] == 2
        assert window[-1].metadata["industrial_raw_v2"]["sequence_gap_before"] == 0
    finally:
        agent.close()


def test_raw_v2_delayed_old_boot_packet_is_accepted_within_recovery_grace(
    tmp_path, monkeypatch
) -> None:
    class RecordingEngine:
        model_version = "raw-v2-test"
        backend_name = "test"

        def __init__(self) -> None:
            self.vectors: list[np.ndarray] = []

        def predict_proba(self, features: np.ndarray) -> tuple[float, float]:
            self.vectors.append(features.copy())
            return 0.1, 0.25

    cfg = load_platform_config()
    engine = RecordingEngine()
    clock = {"now": 100.0}
    monkeypatch.setattr(
        edge_node_module, "_monotonic_seconds", lambda: clock["now"]
    )
    agent = EdgeNodeAgent(
        NODE_ID,
        config=cfg,
        engine=engine,
        buffer=LocalSQLiteBuffer(tmp_path / "boot-session.db"),
    )
    try:
        agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=10,
                capture_start_mono_us_est=10_000_000,
                boot_id="A1B2C3D4E5F60718",
            ),
        )
        restarted = agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=0,
                capture_start_mono_us_est=1000,
                boot_id="1122334455667788",
            ),
        )
        assert restarted is not None
        current_window = agent._windows[f"{DEVICE_ID}:industrial.raw.v2:1"]
        restart_metadata = current_window[-1].metadata["industrial_raw_v2"]
        assert restart_metadata["sequence_reset_detected"] is True
        assert restart_metadata["sequence_gap_before"] == 0

        delayed = agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=11,
                capture_start_mono_us_est=11_000_000,
                boot_id="A1B2C3D4E5F60718",
            ),
        )
        assert delayed is not None
        assert len(agent._windows[f"{DEVICE_ID}:industrial.raw.v2:0"]) == 2
        assert len(agent._windows[f"{DEVICE_ID}:industrial.raw.v2:1"]) == 1
        assert len(engine.vectors) == 3
    finally:
        agent.close()


def test_raw_v2_stream_end_finalizes_unresolved_sequence_gaps(
    tmp_path, monkeypatch
) -> None:
    class RecordingEngine:
        model_version = "raw-v2-test"
        backend_name = "test"

        def __init__(self) -> None:
            self.vectors: list[np.ndarray] = []

        def predict_proba(self, features: np.ndarray) -> tuple[float, float]:
            self.vectors.append(features.copy())
            return 0.1, 0.25

    cfg = load_platform_config()
    engine = RecordingEngine()
    clock = {"now": 100.0}
    monkeypatch.setattr(
        edge_node_module, "_monotonic_seconds", lambda: clock["now"]
    )
    agent = EdgeNodeAgent(
        NODE_ID,
        config=cfg,
        engine=engine,
        buffer=LocalSQLiteBuffer(tmp_path / "ended-stream.db"),
    )
    try:
        agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=8,
                capture_start_mono_us_est=8_000_000,
            ),
        )
        agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=11,
                capture_start_mono_us_est=11_000_000,
            ),
        )
        window = agent._windows[f"{DEVICE_ID}:industrial.raw.v2:0"]
        assert window[-1].metadata["industrial_raw_v2"]["sequence_gap_before"] == 0

        clock["now"] += (
            edge_node_module.RAW_SEQUENCE_REORDER_GRACE_SECONDS + 0.1
        )
        assert agent.flush_expired_industrial_sequence_gaps() == 2
        assert window[-1].metadata["industrial_raw_v2"]["sequence_gap_before"] == 2
        assert window[-1].quality_flag == "sensor_dropout"
        assert extract_industrial_features(deque(window)).vector[7] == pytest.approx(
            2.0 / 4.0
        )
    finally:
        agent.close()


def test_raw_v2_boot_change_finalizes_gaps_on_retired_session(
    tmp_path, monkeypatch
) -> None:
    class RecordingEngine:
        model_version = "raw-v2-test"
        backend_name = "test"

        def predict_proba(self, features: np.ndarray) -> tuple[float, float]:
            return 0.1, 0.25

    cfg = load_platform_config()
    clock = {"now": 200.0}
    monkeypatch.setattr(
        edge_node_module, "_monotonic_seconds", lambda: clock["now"]
    )
    agent = EdgeNodeAgent(
        NODE_ID,
        config=cfg,
        engine=RecordingEngine(),
        buffer=LocalSQLiteBuffer(tmp_path / "boot-gap.db"),
    )
    try:
        for block_seq in (10, 13):
            agent.process_industrial_raw_v2(
                TOPIC,
                _raw_block_payload(
                    block_seq=block_seq,
                    capture_start_mono_us_est=block_seq * 1_000_000,
                    boot_id="A1B2C3D4E5F60718",
                ),
            )
        agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=0,
                capture_start_mono_us_est=1_000,
                boot_id="1122334455667788",
            ),
        )
        old_window = agent._windows[f"{DEVICE_ID}:industrial.raw.v2:0"]
        new_window = agent._windows[f"{DEVICE_ID}:industrial.raw.v2:1"]
        assert old_window[-1].metadata["industrial_raw_v2"]["sequence_gap_before"] == 0

        recovered = agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=11,
                capture_start_mono_us_est=11_000_000,
                boot_id="A1B2C3D4E5F60718",
            ),
        )
        assert recovered is not None
        assert old_window[-1].metadata["industrial_raw_v2"]["sequence_gap_before"] == 0

        clock["now"] += (
            edge_node_module.RAW_SEQUENCE_REORDER_GRACE_SECONDS + 0.1
        )
        assert agent.flush_expired_industrial_sequence_gaps() == 1
        assert old_window[-1].metadata["industrial_raw_v2"]["sequence_gap_before"] == 1
        assert old_window[-1].quality_flag == "sensor_dropout"
        assert new_window[-1].metadata["industrial_raw_v2"]["sequence_gap_before"] == 0
    finally:
        agent.close()


def test_raw_v2_delayed_block_after_gap_finalization_is_ignored(
    tmp_path, monkeypatch
) -> None:
    class RecordingEngine:
        model_version = "raw-v2-test"
        backend_name = "test"

        def __init__(self) -> None:
            self.calls = 0

        def predict_proba(self, features: np.ndarray) -> tuple[float, float]:
            self.calls += 1
            return 0.1, 0.25

    cfg = load_platform_config()
    engine = RecordingEngine()
    clock = {"now": 300.0}
    monkeypatch.setattr(
        edge_node_module, "_monotonic_seconds", lambda: clock["now"]
    )
    agent = EdgeNodeAgent(
        NODE_ID,
        config=cfg,
        engine=engine,
        buffer=LocalSQLiteBuffer(tmp_path / "late-gap-block.db"),
    )
    try:
        for block_seq in (10, 13):
            agent.process_industrial_raw_v2(
                TOPIC,
                _raw_block_payload(
                    block_seq=block_seq,
                    capture_start_mono_us_est=block_seq * 1_000_000,
                ),
            )
        clock["now"] += (
            edge_node_module.RAW_SEQUENCE_REORDER_GRACE_SECONDS + 0.1
        )
        assert agent.flush_expired_industrial_sequence_gaps() == 2
        calls_after_finalization = engine.calls
        window = agent._windows[f"{DEVICE_ID}:industrial.raw.v2:0"]

        assert agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=11,
                capture_start_mono_us_est=11_000_000,
            ),
        ) is None
        assert engine.calls == calls_after_finalization
        assert window[-1].metadata["industrial_raw_v2"]["sequence_gap_before"] == 2
    finally:
        agent.close()


def test_old_boot_id_remains_retired_after_history_exceeds_old_cache_and_restart(
    tmp_path, monkeypatch
) -> None:
    class RecordingEngine:
        model_version = "raw-v2-test"
        backend_name = "test"

        def __init__(self) -> None:
            self.calls = 0

        def predict_proba(self, features: np.ndarray) -> tuple[float, float]:
            self.calls += 1
            return 0.1, 0.25

    cfg = load_platform_config()
    db_path = tmp_path / "boot-history.db"
    clock = {"now": 400.0}
    monkeypatch.setattr(
        edge_node_module, "_monotonic_seconds", lambda: clock["now"]
    )
    engine = RecordingEngine()
    agent = EdgeNodeAgent(
        NODE_ID,
        config=cfg,
        engine=engine,
        buffer=LocalSQLiteBuffer(db_path),
    )
    boot_ids = [f"{index:016X}" for index in range(20)]
    try:
        for index, boot_id in enumerate(boot_ids):
            if index:
                clock["now"] += (
                    edge_node_module.RAW_SEQUENCE_REORDER_GRACE_SECONDS + 0.1
                )
                agent.flush_expired_industrial_sequence_gaps()
            assert agent.process_industrial_raw_v2(
                TOPIC,
                _raw_block_payload(
                    block_seq=0,
                    capture_start_mono_us_est=(index + 1) * 1_000_000,
                    boot_id=boot_id,
                ),
            ) is not None
        clock["now"] += (
            edge_node_module.RAW_SEQUENCE_REORDER_GRACE_SECONDS + 0.1
        )
        agent.flush_expired_industrial_sequence_gaps()
    finally:
        agent.close()

    restarted_engine = RecordingEngine()
    restarted_agent = EdgeNodeAgent(
        NODE_ID,
        config=cfg,
        engine=restarted_engine,
        buffer=LocalSQLiteBuffer(db_path),
    )
    try:
        assert restarted_agent.process_industrial_raw_v2(
            TOPIC,
            _raw_block_payload(
                block_seq=1,
                capture_start_mono_us_est=2_000_000,
                boot_id=boot_ids[0],
            ),
        ) is None
        assert restarted_engine.calls == 0
    finally:
        restarted_agent.close()

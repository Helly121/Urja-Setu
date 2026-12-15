"""
MQTT telemetry publisher and in-memory sink abstractions.
Subscribes to the control topic when a FaultRegistry is attached so fault injections
reach independent simulator subprocesses immediately.
"""

from __future__ import annotations

import logging
from typing import Protocol
import paho.mqtt.client as mqtt

from .config import PlatformConfig, load_platform_config
from .control import ActuatorRegistry, FaultRegistry
from .schemas import ActuatorCommand, FaultCommand, FaultInjectionRequest, SensorReading, build_telemetry_topic

logger = logging.getLogger(__name__)


class TelemetrySink(Protocol):
    """Protocol implemented by both live MQTT publishers and in-memory test sinks."""

    def publish(self, reading: SensorReading) -> str:
        """Emit a SensorReading and return the topic it was published to."""
        ...


class InMemoryTelemetrySink:
    """In-memory sink for fast-forward runs and unit tests."""

    def __init__(self, prefix: str = "urjasetu") -> None:
        self.prefix = prefix
        self.messages: list[tuple[str, SensorReading]] = []

    def publish(self, reading: SensorReading) -> str:
        topic = build_telemetry_topic(
            vertical=reading.vertical,
            node_id=reading.node_id,
            device_id=reading.device_id,
            prefix=self.prefix,
        )
        self.messages.append((topic, reading))
        return topic


class MqttTelemetryPublisher:
    """Publishes SensorReading payloads over MQTT and listens for fault commands."""

    def __init__(
        self,
        config: PlatformConfig | None = None,
        client_id: str = "urjasetu-sensor-pub",
        fault_registry: FaultRegistry | None = None,
        actuator_registry: ActuatorRegistry | None = None,
        host: str | None = None,
        port: int | None = None,
    ) -> None:
        self._config = config or load_platform_config()
        self._fault_registry = fault_registry
        self._actuator_registry = actuator_registry
        self._host = host or self._config.mqtt.host
        self._port = port or self._config.mqtt.port
        self._connected = False

        self._client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
        )
        self._client.username_pw_set(self._config.mqtt.username, self._config.mqtt.password)
        self._client.on_connect = self._on_connect
        self._client.on_message = self._on_message

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: object,
        flags: mqtt.ConnectFlags,
        reason_code: mqtt.ReasonCode,
        properties: mqtt.Properties | None,
    ) -> None:
        self._connected = True
        if self._fault_registry is not None:
            client.subscribe(self._config.mqtt.control_topic, qos=self._config.mqtt.qos)
        if self._actuator_registry is not None:
            client.subscribe(self._config.mqtt.actuator_topic, qos=self._config.mqtt.qos)

    def _on_message(
        self,
        client: mqtt.Client,
        userdata: object,
        msg: mqtt.MQTTMessage,
    ) -> None:
        if msg.topic == self._config.mqtt.actuator_topic and self._actuator_registry is not None:
            try:
                cmd = ActuatorCommand.model_validate_json(msg.payload.decode("utf-8"))
                self._actuator_registry.apply(cmd)
            except Exception as exc:
                logger.warning("Ignoring invalid actuator command payload: %s", exc)
            return

        if self._fault_registry is None:
            return
        try:
            cmd = FaultCommand.model_validate_json(msg.payload.decode("utf-8"))
            if cmd.action == "inject":
                self._fault_registry.inject(
                    FaultInjectionRequest(
                        vertical=cmd.vertical,
                        node_id=cmd.node_id,
                        device_id=cmd.device_id,
                        fault=cmd.fault,
                        duration=max(0.1, cmd.duration_s),
                    )
                )
            elif cmd.action == "clear":
                self._fault_registry.clear(cmd.vertical, cmd.node_id, cmd.device_id)
        except Exception as exc:
            logger.warning("Ignoring invalid fault command payload: %s", exc)

    def connect(self) -> None:
        """Connect to MQTT broker and start background network loop."""
        self._client.connect(
            self._host,
            self._port,
            keepalive=self._config.mqtt.keepalive_s,
        )
        self._client.loop_start()

    def close(self) -> None:
        """Stop network loop and disconnect cleanly."""
        self._client.loop_stop()
        self._client.disconnect()
        self._connected = False

    def publish(self, reading: SensorReading) -> str:
        """Serialize SensorReading as JSON and publish to canonical topic."""
        topic = build_telemetry_topic(
            vertical=reading.vertical,
            node_id=reading.node_id,
            device_id=reading.device_id,
            prefix=self._config.mqtt.topic_prefix,
        )
        self._client.publish(topic, reading.model_dump_json(), qos=self._config.mqtt.qos)
        return topic

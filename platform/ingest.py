"""
MQTT + HTTP Ingestion Service for UrjaSetu Control Plane (Phase 6).
Subscribes to urjasetu/+/+/edge-output and urjasetu/+/+/heartbeat,
persists derived records into SQLAlchemy SQLite, evaluates DecisionEngine
policies, and broadcasts authorized real-time events to WebSocket subscribers.
"""

from __future__ import annotations

import importlib.util
import json
import logging
from pathlib import Path
import sys
from typing import Any, Callable
import paho.mqtt.client as mqtt

from edge.schemas import EdgeOutput, NodeHeartbeat
from sensors.config import PlatformConfig, load_platform_config


def _load_sibling(name: str, filename: str):
    key = f"urjasetu_platform_{name}"
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, Path(__file__).resolve().parent / filename)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[key] = mod
    spec.loader.exec_module(mod)
    return mod


_db_mod = _load_sibling("db", "database.py")
_dec_mod = _load_sibling("decisions", "decisions.py")

ControlPlaneStore = _db_mod.ControlPlaneStore
DecisionEngine = _dec_mod.DecisionEngine
ActuatorDispatcher = _dec_mod.ActuatorDispatcher

logger = logging.getLogger("urjasetu.platform.ingest")


class ControlPlaneIngestor:
    """Bridges live MQTT edge outputs/heartbeats & HTTP test payloads into SQLite + DecisionEngine."""

    def __init__(
        self,
        store: Any,
        decision_engine: Any | None = None,
        config: PlatformConfig | None = None,
        on_ws_event: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        self.config = config or load_platform_config()
        self.store = store
        self.decisions = decision_engine or DecisionEngine(store=store, config=self.config)
        self.on_ws_event = on_ws_event
        self._mqtt_client: mqtt.Client | None = None

    def _emit_ws(self, event_type: str, data: dict[str, Any]) -> None:
        if self.on_ws_event is not None:
            self.on_ws_event(event_type, data)

    def process_edge_output(self, raw_payload: dict[str, Any] | EdgeOutput) -> dict[str, Any]:
        out = raw_payload if isinstance(raw_payload, EdgeOutput) else EdgeOutput.model_validate(raw_payload)
        created, payload = self.store.record_edge_output(out)
        decision: dict[str, Any] | None = None
        if created:
            ev_type = "alert" if out.alert_triggered else "edge_output"
            self._emit_ws(ev_type, payload)
            decision = self.decisions.evaluate_edge_output(out, on_event=self._emit_ws)
        return {
            "ingested": created,
            "output": payload,
            "decision": decision,
            "is_simulated": True,
        }

    def process_heartbeat(self, raw_payload: dict[str, Any] | NodeHeartbeat) -> dict[str, Any]:
        hb = raw_payload if isinstance(raw_payload, NodeHeartbeat) else NodeHeartbeat.model_validate(raw_payload)
        payload = self.store.upsert_heartbeat(hb)
        self._emit_ws("heartbeat", payload)
        return payload

    def start_mqtt(self, host: str | None = None, port: int | None = None) -> None:
        if self._mqtt_client is not None:
            return
        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id="urjasetu-control-plane-ingestor",
        )
        client.username_pw_set(self.config.mqtt.username, self.config.mqtt.password)
        prefix = self.config.mqtt.topic_prefix

        def _on_connect(
            cl: mqtt.Client,
            userdata: object,
            flags: mqtt.ConnectFlags,
            reason_code: mqtt.ReasonCode,
            props: mqtt.Properties | None,
        ) -> None:
            del userdata, flags, reason_code, props
            cl.subscribe(f"{prefix}/+/+/edge-output", qos=self.config.mqtt.qos)
            cl.subscribe(f"{prefix}/+/+/heartbeat", qos=self.config.mqtt.qos)

        def _on_message(cl: mqtt.Client, userdata: object, msg: mqtt.MQTTMessage) -> None:
            del cl, userdata
            try:
                data = json.loads(msg.payload.decode("utf-8"))
                if msg.topic.endswith("/edge-output"):
                    self.process_edge_output(data)
                elif msg.topic.endswith("/heartbeat"):
                    self.process_heartbeat(data)
            except Exception as exc:
                logger.warning("Control plane ingest dropped invalid message on %s: %s", msg.topic, exc)

        client.on_connect = _on_connect
        client.on_message = _on_message
        client.connect(
            host or self.config.mqtt.host,
            port or self.config.mqtt.port,
            keepalive=self.config.mqtt.keepalive_s,
        )
        client.loop_start()
        self._mqtt_client = client
        self.decisions.dispatcher.attach_mqtt(client)

    def stop_mqtt(self) -> None:
        if self._mqtt_client is not None:
            self._mqtt_client.loop_stop()
            self._mqtt_client.disconnect()
            self._mqtt_client = None

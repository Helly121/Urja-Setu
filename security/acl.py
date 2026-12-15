"""
Mosquitto Topic ACL Generator & Python Enforcer (Phase 5).
Ensures each edge node can publish ONLY to its own vertical/node topics
and blocks cross-node publishing.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from sensors.config import PlatformConfig, load_platform_config


Permission = Literal["read", "write", "readwrite"]


@dataclass(frozen=True)
class AclRule:
    user: str
    permission: Permission
    pattern: str


def _mqtt_topic_matches(pattern: str, topic: str) -> bool:
    """Standard MQTT wildcard matching supporting '+' and '#'."""
    p_parts = pattern.split("/")
    t_parts = topic.split("/")
    for idx, pat in enumerate(p_parts):
        if pat == "#":
            return True
        if idx >= len(t_parts):
            return False
        if pat != "+" and pat != t_parts[idx]:
            return False
    return len(p_parts) == len(t_parts)


def generate_mosquitto_acl(
    config: PlatformConfig | None = None,
    output_path: str | Path | None = None,
) -> Path:
    """Generate deploy/mosquitto/acl enforcing strict per-node topic isolation."""
    cfg = config or load_platform_config()
    prefix = cfg.mqtt.topic_prefix
    out = Path(output_path or cfg.phase5.acl.mosquitto_acl_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    lines: list[str] = [
        "# UrjaSetu Mosquitto Topic ACLs (auto-generated from config/platform.yaml)",
        "# Admin/orchestrator account",
        f"user {cfg.mqtt.username}",
        f"topic readwrite {prefix}/#",
        "",
    ]

    node_verticals: list[tuple[str, str]] = []
    for nid in cfg.verticals.energy.nodes:
        node_verticals.append((nid, "energy"))
    for fid in cfg.verticals.industrial.factories:
        node_verticals.append((fid, "industrial"))
    node_verticals.append((cfg.verticals.civic.node_id, "civic"))
    for junc in cfg.verticals.civic.junctions:
        node_verticals.append((junc.device_id, "civic"))

    for node_id, vertical in node_verticals:
        lines.append(f"user {node_id}")
        lines.append(f"topic readwrite {prefix}/{vertical}/{node_id}/#")
        if vertical == "civic" and node_id != cfg.verticals.civic.node_id:
            lines.append(f"topic read {prefix}/civic/{cfg.verticals.civic.node_id}/{node_id}/telemetry")
        lines.append(f"topic read {prefix}/control/#")
        lines.append(f"topic read {prefix}/fl/{vertical}/#")
        lines.append("")

    out.write_text("\n".join(lines), encoding="utf-8")
    return out


class AclEnforcer:
    """Parses Mosquitto ACL file and evaluates per-user topic publish/subscribe rights."""

    def __init__(self, rules: list[AclRule]) -> None:
        self._rules = rules

    @classmethod
    def from_file(cls, acl_path: str | Path) -> "AclEnforcer":
        rules: list[AclRule] = []
        current_user: str | None = None
        for raw in Path(acl_path).read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("user "):
                current_user = line.split(maxsplit=1)[1].strip()
            elif line.startswith("topic ") and current_user is not None:
                parts = line.split(maxsplit=2)
                if len(parts) == 3:
                    perm = parts[1]
                    pat = parts[2]
                    if perm in ("read", "write", "readwrite"):
                        rules.append(AclRule(user=current_user, permission=perm, pattern=pat))  # type: ignore[arg-type]
        return cls(rules)

    def can_publish(self, user: str, topic: str) -> bool:
        for r in self._rules:
            if r.user == user and r.permission in ("write", "readwrite"):
                if _mqtt_topic_matches(r.pattern, topic):
                    return True
        return False

    def can_subscribe(self, user: str, topic: str) -> bool:
        for r in self._rules:
            if r.user == user and r.permission in ("read", "readwrite"):
                if _mqtt_topic_matches(r.pattern, topic):
                    return True
        return False

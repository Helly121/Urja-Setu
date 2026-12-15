"""
Generate a Mosquitto-compatible PBKDF2-SHA512 ($7$) dev password file
from config/platform.yaml credentials.
"""

from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path
import yaml


def make_mosquitto_hash(password: str, salt: bytes | None = None, iterations: int = 101) -> str:
    """Create a Mosquitto $7$ PBKDF2-SHA512 hash string."""
    if salt is None:
        salt = os.urandom(12)
    dk = hashlib.pbkdf2_hmac("sha512", password.encode("utf-8"), salt, iterations, dklen=64)
    salt_b64 = base64.b64encode(salt).decode("ascii")
    dk_b64 = base64.b64encode(dk).decode("ascii")
    return f"$7${iterations}${salt_b64}${dk_b64}"


def write_dev_passwd(
    config_path: Path = Path("config/platform.yaml"),
    output_path: Path = Path("deploy/mosquitto/passwd"),
) -> Path:
    """Read MQTT dev credentials from platform.yaml and write Mosquitto passwd file."""
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    mqtt_cfg = raw["mqtt"]
    username = str(mqtt_cfg["username"])
    password = str(mqtt_cfg["password"])
    # Deterministic salt for reproducible dev artifact
    salt = hashlib.sha256(f"urjasetu-dev-salt:{username}".encode("utf-8")).digest()[:12]
    hashed = make_mosquitto_hash(password, salt=salt)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(f"{username}:{hashed}\n", encoding="utf-8")
    return output_path


if __name__ == "__main__":
    out = write_dev_passwd()
    print(f"Generated dev Mosquitto password file at {out}")

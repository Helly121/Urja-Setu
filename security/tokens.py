"""
Zero-dependency HMAC-SHA256 JWT Device Token Issuer & Verifier (Phase 5).
Complements mTLS certificates with short-lived per-node device identities.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_decode(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode((s + pad).encode("ascii"))


def generate_jwt_secret() -> str:
    return secrets.token_hex(32)


def issue_device_token(
    *,
    node_id: str,
    vertical: str,
    secret: str,
    ttl_seconds: int = 86400,
    now_s: float | None = None,
) -> str:
    """Issue an HS256 JWT device token bound to node_id and vertical."""
    issued = int(time.time() if now_s is None else now_s)
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": node_id,
        "vertical": vertical,
        "iat": issued,
        "exp": issued + ttl_seconds,
        "iss": "urjasetu-ca",
    }
    h_b64 = _b64u_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64u_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64u_encode(sig)}"


def verify_device_token(
    token: str,
    *,
    secret: str,
    now_s: float | None = None,
) -> dict[str, Any]:
    """Verify HS256 JWT signature and expiration; return claims or raise ValueError."""
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Malformed JWT token")
    h_b64, p_b64, sig_b64 = parts
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    if not hmac.compare_digest(_b64u_decode(sig_b64), expected_sig):
        raise ValueError("Invalid JWT signature")

    claims = json.loads(_b64u_decode(p_b64).decode("utf-8"))
    current = time.time() if now_s is None else now_s
    if current > float(claims.get("exp", 0)):
        raise ValueError("Expired JWT device token")
    return claims

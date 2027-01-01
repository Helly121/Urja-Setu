"""
JWT Authentication & Role-Based Access Control (RBAC) for UrjaSetu Control Plane (Phase 6).

Roles:
  - industry_operator: scoped to own factory node(s) (machines, alerts, maintenance work orders)
  - utility_admin: scoped to energy vertical (grid, theft cases, energy FL orchestration)
  - civic_authority: scoped to civic vertical (junctions, signal timing, streetlights, water)
  - auditor: read-only access to privacy ledger, audit log, attack results, and benchmarks
  - platform_admin: unrestricted platform governance across all verticals, FL, and security
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import importlib.util
import json
from pathlib import Path
import sys
from typing import Any

from fastapi import Depends, HTTPException, Request, WebSocket, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from sensors.config import PlatformConfig, load_platform_config


def _load_db_mod():
    if "urjasetu_platform_db" in sys.modules:
        return sys.modules["urjasetu_platform_db"]
    p = Path(__file__).resolve().parent / "database.py"
    spec = importlib.util.spec_from_file_location("urjasetu_platform_db", p)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["urjasetu_platform_db"] = mod
    spec.loader.exec_module(mod)
    return mod


_db_mod = _load_db_mod()
verify_password = _db_mod.verify_password

_bearer_scheme = HTTPBearer(auto_error=False)


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_s: int
    username: str
    role: str
    allowed_verticals: list[str]
    allowed_nodes: list[str]


@dataclass(frozen=True)
class UserClaims:
    username: str
    role: str
    allowed_verticals: list[str]
    allowed_nodes: list[str]

    def is_admin(self) -> bool:
        return self.role == "platform_admin"

    def is_auditor(self) -> bool:
        return self.role == "auditor"

    def can_view_operational(self) -> bool:
        return not self.is_auditor()

    def can_access_vertical(self, vertical: str) -> bool:
        if self.is_admin():
            return True
        if self.is_auditor():
            return False
        return "*" in self.allowed_verticals or vertical in self.allowed_verticals

    def can_access_node(self, vertical: str, node_id: str) -> bool:
        if not self.can_access_vertical(vertical):
            return False
        return "*" in self.allowed_nodes or node_id in self.allowed_nodes

    def can_approve_decision(self, vertical: str) -> bool:
        if self.is_admin():
            return True
        return {
            "energy": self.role == "utility_admin",
            "industrial": self.role == "industry_operator",
            "civic": self.role == "civic_authority",
        }.get(vertical, False)

    def can_control_fl(self, vertical: str) -> bool:
        if self.is_admin():
            return True
        return self.role == "utility_admin" and vertical == "energy"

    def can_view_security(self, *, vertical: str | None = None) -> bool:
        if self.role in ("platform_admin", "auditor"):
            return True
        if self.role == "utility_admin" and (vertical is None or vertical == "energy"):
            return True
        return False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode(text + pad)


def load_auth_secret(cfg: PlatformConfig) -> str:
    p = Path(cfg.phase6.auth.jwt_secret_file)
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    p.parent.mkdir(parents=True, exist_ok=True)
    secret = hashlib.sha256(f"{cfg.platform.name}-phase6-{cfg.platform.seed}".encode("utf-8")).hexdigest()
    p.write_text(secret, encoding="utf-8")
    return secret


def issue_user_jwt(claims: UserClaims, *, secret: str, ttl_hours: int = 12) -> str:
    now = datetime.now(timezone.utc)
    exp = now + timedelta(hours=ttl_hours)
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    payload = _b64url_encode(
        json.dumps(
            {
                "sub": claims.username,
                "role": claims.role,
                "allowed_verticals": claims.allowed_verticals,
                "allowed_nodes": claims.allowed_nodes,
                "iat": int(now.timestamp()),
                "exp": int(exp.timestamp()),
            },
            separators=(",", ":"),
        ).encode("utf-8")
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url_encode(sig)}"


def verify_user_jwt(token: str, *, secret: str) -> UserClaims:
    try:
        h_b64, p_b64, s_b64 = token.split(".", 2)
    except ValueError as exc:
        raise ValueError("Malformed JWT token") from exc
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    actual_sig = _b64url_decode(s_b64)
    if not hmac.compare_digest(expected_sig, actual_sig):
        raise ValueError("Invalid JWT signature")
    data: dict[str, Any] = json.loads(_b64url_decode(p_b64).decode("utf-8"))
    if int(datetime.now(timezone.utc).timestamp()) > int(data.get("exp", 0)):
        raise ValueError("JWT token expired")
    return UserClaims(
        username=str(data["sub"]),
        role=str(data["role"]),
        allowed_verticals=list(data.get("allowed_verticals", [])),
        allowed_nodes=list(data.get("allowed_nodes", [])),
    )


def authenticate_user(store: Any, username: str, password: str, cfg: PlatformConfig) -> TokenResponse:
    row = store.get_user(username)
    if row is None or row.disabled or not verify_password(password, row.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    claims = UserClaims(
        username=row.username,
        role=row.role,
        allowed_verticals=json.loads(row.allowed_verticals_json),
        allowed_nodes=json.loads(row.allowed_nodes_json),
    )
    secret = load_auth_secret(cfg)
    ttl_h = int(cfg.phase6.auth.token_ttl_hours)
    token = issue_user_jwt(claims, secret=secret, ttl_hours=ttl_h)
    return TokenResponse(
        access_token=token,
        expires_in_s=ttl_h * 3600,
        username=claims.username,
        role=claims.role,
        allowed_verticals=claims.allowed_verticals,
        allowed_nodes=claims.allowed_nodes,
    )


def get_current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> UserClaims:
    if creds is None or not creds.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")
    cfg: PlatformConfig = request.app.state.config
    secret = load_auth_secret(cfg)
    try:
        return verify_user_jwt(creds.credentials, secret=secret)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc


def verify_websocket_user(websocket: WebSocket, cfg: PlatformConfig) -> UserClaims:
    token = websocket.query_params.get("token")
    if not token:
        auth_hdr = websocket.headers.get("authorization", "")
        if auth_hdr.lower().startswith("bearer "):
            token = auth_hdr[7:].strip()
    if not token:
        raise ValueError("Missing WebSocket JWT token (?token=... or Authorization: Bearer)")
    return verify_user_jwt(token, secret=load_auth_secret(cfg))

"""
UrjaSetu Security & Privacy Primitives (Phase 5).
Provides:
  - X25519 pairwise-mask Secure Aggregation (Bonawitz-style)
  - Ed25519 signed model updates + nonce/round anti-replay
  - Append-only SHA-256 hash-chained audit log + tamper detector
  - HMAC-SHA256 JWT device tokens
  - Mosquitto topic ACL generator & enforcer
"""

from .acl import AclEnforcer, generate_mosquitto_acl
from .audit import AuditLogger, AuditVerifyResult, verify_audit_log
from .secagg import PairwiseSecAggClient, SecAggServerSession
from .signing import SignedUpdateEnvelope, UpdateVerifier, compute_weights_sha256, sign_weights_update
from .tokens import issue_device_token, verify_device_token

__all__ = [
    "AclEnforcer",
    "AuditLogger",
    "AuditVerifyResult",
    "PairwiseSecAggClient",
    "SecAggServerSession",
    "SignedUpdateEnvelope",
    "UpdateVerifier",
    "compute_weights_sha256",
    "generate_mosquitto_acl",
    "issue_device_token",
    "sign_weights_update",
    "verify_audit_log",
    "verify_device_token",
]

"""
Append-Only SHA-256 Hash-Chained Audit Log & Tamper Verification CLI (Phase 5).
Every entry records: index, prev_hash, entry_hash, ts, actor (who), action (what), round, checksum, details.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import threading
from typing import Any


GENESIS_HASH = "0" * 64


def _compute_entry_hash(entry_without_hash: dict[str, Any]) -> str:
    canonical = json.dumps(entry_without_hash, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


@dataclass(frozen=True)
class AuditVerifyResult:
    valid: bool
    entries_checked: int
    broken_at_index: int | None
    reason: str


class AuditLogger:
    """Thread-safe append-only hash-chained JSONL audit log."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._next_index, self._last_hash = self._load_tail()

    def _load_tail(self) -> tuple[int, str]:
        if not self.path.exists():
            return 0, GENESIS_HASH
        lines = [ln.strip() for ln in self.path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if not lines:
            return 0, GENESIS_HASH
        last = json.loads(lines[-1])
        return int(last["index"]) + 1, str(last["entry_hash"])

    def append(
        self,
        *,
        actor: str,
        action: str,
        fl_round: int,
        checksum: str,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Append a cryptographically chained entry and flush to disk."""
        with self._lock:
            body = {
                "index": self._next_index,
                "prev_hash": self._last_hash,
                "ts": datetime.now(timezone.utc).isoformat(),
                "actor": actor,
                "action": action,
                "round": fl_round,
                "checksum": checksum,
                "details": details or {},
            }
            entry_hash = _compute_entry_hash(body)
            full_entry = {**body, "entry_hash": entry_hash}
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(full_entry, sort_keys=True) + "\n")
            self._next_index += 1
            self._last_hash = entry_hash
            return full_entry


def verify_audit_log(path: str | Path) -> AuditVerifyResult:
    """Verify hash chain integrity of an audit log file from genesis to tail."""
    log_path = Path(path)
    if not log_path.exists():
        return AuditVerifyResult(valid=True, entries_checked=0, broken_at_index=None, reason="empty_or_missing")

    lines = [ln.strip() for ln in log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    expected_prev = GENESIS_HASH

    for idx, line in enumerate(lines):
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            return AuditVerifyResult(valid=False, entries_checked=idx, broken_at_index=idx, reason=f"corrupt_json: {exc}")

        if entry.get("index") != idx:
            return AuditVerifyResult(valid=False, entries_checked=idx, broken_at_index=idx, reason="index_sequence_mismatch")
        if entry.get("prev_hash") != expected_prev:
            return AuditVerifyResult(valid=False, entries_checked=idx, broken_at_index=idx, reason="prev_hash_chain_broken")

        stored_hash = entry.get("entry_hash")
        body = {k: v for k, v in entry.items() if k != "entry_hash"}
        computed = _compute_entry_hash(body)
        if stored_hash != computed:
            return AuditVerifyResult(valid=False, entries_checked=idx, broken_at_index=idx, reason="entry_hash_tampered")

        expected_prev = str(stored_hash)

    return AuditVerifyResult(valid=True, entries_checked=len(lines), broken_at_index=None, reason="ok")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="UrjaSetu Audit Log Verifier")
    sub = parser.add_subparsers(dest="cmd", required=True)
    ver_p = sub.add_parser("verify", help="Verify hash-chained audit log integrity")
    ver_p.add_argument("--path", default="platform/data/audit_log.jsonl")
    args = parser.parse_args(argv)

    if args.cmd == "verify":
        res = verify_audit_log(args.path)
        print(json.dumps(res.__dict__, indent=2))
        return 0 if res.valid else 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

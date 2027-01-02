from __future__ import annotations

import os

from cryptography.fernet import Fernet, InvalidToken


class TrafficCredentialError(RuntimeError):
    pass


def _credential_cipher() -> Fernet:
    key = os.environ.get("URJASETU_TRAFFIC_CREDENTIAL_KEY")
    if not key:
        raise TrafficCredentialError(
            "URJASETU_TRAFFIC_CREDENTIAL_KEY must be configured before saving RTSP sources"
        )
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise TrafficCredentialError("RTSP credential encryption key is invalid") from exc


def encrypt_rtsp_url(url: str) -> str:
    return _credential_cipher().encrypt(url.encode("utf-8")).decode("ascii")


def decrypt_rtsp_url(token: str) -> str:
    try:
        return _credential_cipher().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError) as exc:
        raise TrafficCredentialError("Stored RTSP source credentials cannot be decrypted") from exc

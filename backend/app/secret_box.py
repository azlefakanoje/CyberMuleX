"""Encryption at rest for MFA secrets, and the key used to hash recovery codes.

TOTP secrets must be readable by the server to verify codes, so they are encrypted (not hashed) with
Fernet (AES-128-CBC + HMAC-SHA256, from the `cryptography` package). The Fernet key is derived with
HKDF-SHA256 from MFA_ENCRYPTION_KEY, or from SECRET_KEY when MFA_ENCRYPTION_KEY is empty; separate HKDF
labels keep the MFA key independent of the JWT signing use of SECRET_KEY.

`cryptography` is imported lazily: without it the API still runs, and only MFA operations fail with
MfaUnavailableError (reported as 503).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
from functools import lru_cache

from app.config import settings

_FERNET_INFO = b"cybermulex/mfa-totp-secret/v1"
_RECOVERY_PEPPER_INFO = b"cybermulex/mfa-recovery-code/v1"


class MfaUnavailableError(RuntimeError):
    """MFA cannot be used on this server (the `cryptography` package is not installed)."""


class SecretDecryptionError(RuntimeError):
    """A stored secret cannot be decrypted (wrong key or tampered data). Never includes the data."""


def _key_material() -> bytes:
    return (settings.mfa_encryption_key or settings.secret_key).encode("utf-8")


@lru_cache(maxsize=4)
def _fernet_for(material: bytes):
    try:
        from cryptography.fernet import Fernet
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    except ImportError as exc:  # pragma: no cover - exercised only without the dependency
        raise MfaUnavailableError("MFA requires the 'cryptography' package (pip install -r requirements.txt).") from exc
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=_FERNET_INFO).derive(material)
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_secret(plaintext: str) -> str:
    return _fernet_for(_key_material()).encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(token: str) -> str:
    from cryptography.fernet import InvalidToken

    try:
        return _fernet_for(_key_material()).decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise SecretDecryptionError("Stored MFA secret cannot be decrypted with the configured key.") from None


def recovery_code_pepper() -> bytes:
    """HMAC key for recovery-code hashes (HKDF-style extract/expand with the standard library)."""
    prk = hmac.new(b"cybermulex-recovery-salt", _key_material(), hashlib.sha256).digest()
    return hmac.new(prk, _RECOVERY_PEPPER_INFO + b"\x01", hashlib.sha256).digest()

"""Time-based one-time passwords (RFC 6238, HMAC-SHA1, 6 digits, 30-second steps) and recovery codes.

Standard library only. Compatible with common authenticator apps (Google Authenticator, Microsoft
Authenticator, 1Password, Aegis, ...), which use exactly these parameters by default.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from typing import List, Optional
from urllib.parse import quote, urlencode

STEP_SECONDS = 30
DIGITS = 6
SECRET_BYTES = 20  # 160 bits, the RFC 4226 recommendation for HMAC-SHA1
VERIFY_WINDOW = 1  # accept the previous/next step to tolerate clock drift (about +/- 30 s)

RECOVERY_CODE_COUNT = 10
_RECOVERY_CODE_CHARS = 16  # base32 characters -> 80 bits per code
_BASE32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"


def new_secret() -> str:
    """A random base32 secret (no padding), as shown to the user for manual entry."""
    return base64.b32encode(secrets.token_bytes(SECRET_BYTES)).decode("ascii").rstrip("=")


def _key(secret_b32: str) -> bytes:
    cleaned = secret_b32.strip().replace(" ", "").upper()
    return base64.b32decode(cleaned + "=" * (-len(cleaned) % 8))


def code_at(secret_b32: str, step: int) -> str:
    """The TOTP code for a given 30-second step counter (RFC 4226 dynamic truncation)."""
    digest = hmac.new(_key(secret_b32), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % (10**DIGITS)).zfill(DIGITS)


def current_step(now: Optional[float] = None) -> int:
    return int((time.time() if now is None else now) // STEP_SECONDS)


def verify(secret_b32: str, code: str, *, last_used_step: Optional[int] = None, now: Optional[float] = None) -> Optional[int]:
    """Return the matching step if `code` is valid now (+/- VERIFY_WINDOW) and newer than `last_used_step`.

    Returning the step lets the caller store it, so the same code cannot be replayed within its window.
    """
    candidate = "".join(ch for ch in code if not ch.isspace())
    if len(candidate) != DIGITS or not candidate.isdigit():
        return None
    base = current_step(now)
    matched: Optional[int] = None
    for step in range(base - VERIFY_WINDOW, base + VERIFY_WINDOW + 1):
        # Compare every candidate (no early exit) to keep timing independent of which step matched.
        if hmac.compare_digest(code_at(secret_b32, step), candidate) and matched is None:
            matched = step
    if matched is None or (last_used_step is not None and matched <= last_used_step):
        return None
    return matched


def provisioning_uri(secret_b32: str, account_name: str, issuer: str) -> str:
    """otpauth:// URI for authenticator apps (they can also take the secret typed in manually)."""
    label = quote(f"{issuer}:{account_name}", safe="")
    params = urlencode({"secret": secret_b32, "issuer": issuer, "algorithm": "SHA1", "digits": DIGITS, "period": STEP_SECONDS})
    return f"otpauth://totp/{label}?{params}"


def new_recovery_codes(count: int = RECOVERY_CODE_COUNT) -> List[str]:
    """Random single-use codes formatted XXXX-XXXX-XXXX-XXXX (80 bits each)."""
    codes = []
    for _ in range(count):
        raw = "".join(secrets.choice(_BASE32) for _ in range(_RECOVERY_CODE_CHARS))
        codes.append("-".join(raw[i : i + 4] for i in range(0, _RECOVERY_CODE_CHARS, 4)))
    return codes


def normalize_recovery_code(code: str) -> str:
    return "".join(ch for ch in code.upper() if ch.isalnum())


def hash_recovery_code(code: str, pepper: bytes) -> str:
    """Keyed hash (HMAC-SHA256) of a normalized recovery code: a database leak alone cannot test guesses."""
    return hmac.new(pepper, normalize_recovery_code(code).encode("ascii"), hashlib.sha256).hexdigest()

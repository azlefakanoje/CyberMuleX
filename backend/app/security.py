"""Password verification and JWT access-token handling for investigator authentication."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import bcrypt
import jwt

from app.config import settings

logger = logging.getLogger("cybermulex.security")

JWT_ALGORITHM = "HS256"
TOKEN_TYPE_ACCESS = "access"
REQUIRED_CLAIMS = ["sub", "exp", "iat", "type"]

# Pre-computed hash used to keep login timing similar when the username does not exist,
# so response time does not reveal which usernames are registered.
_DUMMY_PASSWORD_HASH = bcrypt.hashpw(b"cybermulex-timing-equaliser", bcrypt.gensalt()).decode("utf-8")


class TokenExpiredError(Exception):
    """Raised when a structurally valid JWT is past its expiry time."""


class TokenInvalidError(Exception):
    """Raised when a JWT is malformed, tampered with, or missing required claims."""


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Return True only if plain_password matches the stored bcrypt hash."""
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError as exc:
        # bcrypt raises ValueError for a malformed stored hash; treat as a failed match, but log it.
        logger.error("Stored password hash is malformed; rejecting login: %s", exc)
        return False


def burn_password_check(plain_password: str) -> None:
    """Run one bcrypt check against a dummy hash (used when the user does not exist)."""
    bcrypt.checkpw(plain_password.encode("utf-8"), _DUMMY_PASSWORD_HASH.encode("utf-8"))


def create_access_token(
    username: str,
    user_id: int,
    role: str,
    expires_delta: Optional[timedelta] = None,
) -> tuple[str, datetime]:
    """Create a signed HS256 access token. Returns (token, expiry_datetime_utc)."""
    now = datetime.now(timezone.utc)
    delta = expires_delta if expires_delta is not None else timedelta(
        minutes=settings.access_token_expire_minutes
    )
    expires_at = now + delta
    payload: Dict[str, Any] = {
        "sub": username,
        "uid": user_id,
        "role": role,
        "type": TOKEN_TYPE_ACCESS,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(payload, settings.secret_key, algorithm=JWT_ALGORITHM)
    return token, expires_at


def decode_access_token(token: str) -> Dict[str, Any]:
    """Decode and validate an access token.

    Raises TokenExpiredError for expired tokens and TokenInvalidError for anything else
    (bad signature, wrong algorithm, malformed token, missing/invalid claims).
    """
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[JWT_ALGORITHM],
            options={"require": REQUIRED_CLAIMS},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenExpiredError("Token has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenInvalidError(f"Invalid token: {exc}") from exc

    if payload.get("type") != TOKEN_TYPE_ACCESS:
        raise TokenInvalidError("Invalid token: not an access token.")
    subject = payload.get("sub")
    if not isinstance(subject, str) or not subject.strip():
        raise TokenInvalidError("Invalid token: subject claim is missing or empty.")
    return payload

"""Shared FastAPI dependencies (authentication, authorization, JSON-column parsing).

Token validation is read-only (GET endpoints must not write to the database). A bearer token is accepted
only when all of these hold:
  * signature, expiry, type and required claims are valid (app.security);
  * the user exists, matches the token's uid and is active;
  * the token's `ver` equals the user's token_version (bumped by "sign out everywhere", password change,
    role change, deactivation, MFA reset);
  * its jti is not revoked: the AuthSession row (tokens issued at sign-in) is not revoked or expired,
    and the jti is not on the denylist (tokens without a session row).
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Annotated, Any, Callable, Dict, Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.auth_service import restriction, utcnow
from app.database import get_db
from app.models import AuthSession, AuthUser, RevokedToken
from app.permissions import has_permission
from app.security import TokenExpiredError, TokenInvalidError, decode_access_token

logger = logging.getLogger("cybermulex.api")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/token", auto_error=False)

DbSession = Annotated[Session, Depends(get_db)]

RESTRICTION_MESSAGES = {
    "password_change_required": "Password change required before using the application.",
    "mfa_enrollment_required": "Multi-factor authentication must be set up before using the application.",
}


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


@dataclass
class AuthContext:
    user: AuthUser
    claims: Dict[str, Any]
    session: Optional[AuthSession]


def get_auth_context(
    db: DbSession,
    token: Annotated[Optional[str], Depends(oauth2_scheme)],
) -> AuthContext:
    """Authenticate the bearer token (no restriction checks). Raises 401."""
    if not token:
        raise _unauthorized("Not authenticated.")
    try:
        payload = decode_access_token(token)
    except TokenExpiredError as exc:
        raise _unauthorized("Token has expired.") from exc
    except TokenInvalidError as exc:
        logger.info("Rejected bearer token: %s", exc)
        raise _unauthorized("Could not validate credentials.") from exc

    user = db.query(AuthUser).filter(AuthUser.username == payload["sub"]).first()
    if user is None:
        raise _unauthorized("Could not validate credentials.")
    if "uid" in payload and payload["uid"] != user.id:
        # Username was re-created with a different identity after the token was issued.
        raise _unauthorized("Could not validate credentials.")
    if not user.is_active:
        raise _unauthorized("Account is disabled.")
    if payload["ver"] != (user.token_version or 0):
        raise _unauthorized("Session has been revoked.")

    session = db.get(AuthSession, payload["jti"])
    if session is not None:
        if session.user_id != user.id or session.revoked_at is not None:
            raise _unauthorized("Session has been revoked.")
        if session.expires_at <= utcnow():
            raise _unauthorized("Token has expired.")
    elif db.get(RevokedToken, payload["jti"]) is not None:
        raise _unauthorized("Session has been revoked.")
    return AuthContext(user=user, claims=payload, session=session)


CurrentAuth = Annotated[AuthContext, Depends(get_auth_context)]


def get_current_account(ctx: CurrentAuth) -> AuthUser:
    """Authenticated user, even while a password change or MFA enrolment is pending (account endpoints)."""
    return ctx.user


def get_current_investigator(ctx: CurrentAuth) -> AuthUser:
    """Authenticated user with a fully usable session; 403 while the account is restricted."""
    reason = restriction(ctx.user)
    if reason is not None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=RESTRICTION_MESSAGES[reason])
    return ctx.user


CurrentAccount = Annotated[AuthUser, Depends(get_current_account)]
CurrentInvestigator = Annotated[AuthUser, Depends(get_current_investigator)]


def require_permission(permission: str) -> Callable[..., AuthUser]:
    """Dependency factory: 403 unless the user's role grants `permission` (deny unknown roles)."""

    def _check(user: CurrentInvestigator) -> AuthUser:
        if not has_permission(user.role, permission):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Your role does not permit this action.")
        return user

    _check.__name__ = f"require_{permission.replace(':', '_')}"
    return _check


def parse_json_column(raw: Optional[str], field_name: str, record_id: str) -> Optional[Any]:
    """Parse a stored JSON text column; raise a clear 500 if the stored data is corrupt."""
    if raw is None or raw == "":
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        logger.error("Corrupt JSON in %s for record %s: %s", field_name, record_id, exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Stored '{field_name}' for record '{record_id}' is not valid JSON.",
        ) from exc

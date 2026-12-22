"""Shared FastAPI dependencies (authentication, JSON-column parsing)."""
from __future__ import annotations

import json
import logging
from typing import Annotated, Any, Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuthUser
from app.security import TokenExpiredError, TokenInvalidError, decode_access_token

logger = logging.getLogger("cybermulex.api")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/token", auto_error=False)

DbSession = Annotated[Session, Depends(get_db)]


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_investigator(
    db: DbSession,
    token: Annotated[Optional[str], Depends(oauth2_scheme)],
) -> AuthUser:
    """Resolve the authenticated investigator from the Bearer token, or raise 401."""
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
    return user


CurrentInvestigator = Annotated[AuthUser, Depends(get_current_investigator)]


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

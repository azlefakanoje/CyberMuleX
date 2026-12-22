"""Investigator authentication routes."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.dependencies import CurrentInvestigator, DbSession
from app.models import AuthUser
from app.schemas import InvestigatorOut, LoginRequest, TokenResponse
from app.security import burn_password_check, create_access_token, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])

_INVALID_CREDENTIALS = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Incorrect username or password.",
    headers={"WWW-Authenticate": "Bearer"},
)


def _authenticate(db: Session, username: str, password: str) -> TokenResponse:
    user = db.query(AuthUser).filter(AuthUser.username == username).first()
    if user is None:
        burn_password_check(password)
        raise _INVALID_CREDENTIALS
    if not verify_password(password, user.password_hash):
        raise _INVALID_CREDENTIALS

    token, expires_at = create_access_token(username=user.username, user_id=user.id, role=user.role)
    remaining = int((expires_at - datetime.now(timezone.utc)).total_seconds())
    return TokenResponse(
        access_token=token,
        expires_at=expires_at,
        expires_in_seconds=max(remaining, 0),
        investigator=InvestigatorOut.model_validate(user),
    )


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, db: DbSession) -> TokenResponse:
    """JSON login for the investigator dashboard."""
    return _authenticate(db, body.username, body.password)


@router.post("/token", response_model=TokenResponse)
def token(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: DbSession,
) -> TokenResponse:
    """OAuth2 password-flow login (form-encoded), used by the OpenAPI 'Authorize' button."""
    if not form.username or len(form.username) > 64 or len(form.password) > 256:
        raise _INVALID_CREDENTIALS
    return _authenticate(db, form.username, form.password)


@router.get("/me", response_model=InvestigatorOut)
def me(current: CurrentInvestigator) -> AuthUser:
    """Return the authenticated investigator's profile."""
    return current

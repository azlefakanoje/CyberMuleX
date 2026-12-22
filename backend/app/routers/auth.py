"""Investigator authentication: sign-in (password, then TOTP when enrolled), sessions, password, MFA.

Brute-force protection on every credential check (sign-in, MFA verification, re-authentication):
per-IP and per-username throttling (429) plus account lockout after consecutive failures. Locked,
disabled and unknown accounts all get the same 401 as a wrong password, so responses do not reveal
which usernames exist. Passwords, tokens, TOTP secrets and recovery codes are never logged or stored
in plain text.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Optional, Union

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app import auth_service as svc
from app.config import settings
from app.dependencies import CurrentAccount, CurrentAuth, DbSession
from app.models import AuthSession, AuthUser, RevokedToken
from app.permissions import permissions_for
from app.schemas import (
    InvestigatorOut,
    LoginRequest,
    MfaChallengeResponse,
    MfaCodeRequest,
    MfaProtectedRequest,
    MfaSetupResponse,
    MfaStatusResponse,
    MfaVerifyRequest,
    PasswordChangeRequest,
    PasswordConfirmRequest,
    RecoveryCodesResponse,
    SessionListResponse,
    SessionOut,
    TokenResponse,
)
from app.secret_box import MfaUnavailableError, SecretDecryptionError
from app.security import (
    TokenExpiredError,
    TokenInvalidError,
    burn_password_check,
    create_mfa_challenge_token,
    decode_mfa_challenge_token,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

_INVALID_CREDENTIALS = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Incorrect username or password.",
    headers={"WWW-Authenticate": "Bearer"},
)
_INVALID_CODE = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication code.")
_CHALLENGE_EXPIRED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED, detail="Sign-in challenge is invalid or has expired. Sign in again."
)


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


def investigator_out(user: AuthUser) -> InvestigatorOut:
    out = InvestigatorOut.model_validate(user)
    out.permissions = sorted(permissions_for(user.role))
    out.mfa_enabled = bool(user.mfa_enabled)
    out.must_change_password = bool(user.must_change_password)
    out.mfa_enrollment_required = svc.mfa_enrollment_required(user)
    out.restriction = svc.restriction(user)
    return out


def _token_response(db: Session, user: AuthUser, request: Request, *, mfa_verified: bool) -> TokenResponse:
    svc.register_success(user)
    svc.purge_expired(db)
    issued = svc.issue_session(db, user, request, mfa_verified=mfa_verified)
    svc.record_event(db, svc.LOGIN_SUCCESS, "success", request=request, user=user, detail="mfa" if mfa_verified else "password")
    db.commit()
    remaining = int((issued.expires_at - datetime.now(timezone.utc)).total_seconds())
    return TokenResponse(
        access_token=issued.token,
        expires_at=issued.expires_at,
        expires_in_seconds=max(remaining, 0),
        investigator=investigator_out(user),
    )


def _mfa_unavailable() -> HTTPException:
    return HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Multi-factor authentication is unavailable on this server.")


def _authenticate(
    db: Session, request: Request, username: str, password: str, *, allow_mfa_challenge: bool
) -> Union[TokenResponse, MfaChallengeResponse]:
    svc.throttle_sign_in(db, request, username)
    user = db.query(AuthUser).filter(AuthUser.username == username).first()
    if user is None:
        burn_password_check(password)
        svc.note_failed_sign_in(username)
        svc.record_event(db, svc.LOGIN_FAILURE, "failure", request=request, username=username, detail="unknown user")
        db.commit()
        raise _INVALID_CREDENTIALS
    if not user.is_active or svc.is_locked(user):
        burn_password_check(password)  # same work and same answer as a wrong password
        svc.note_failed_sign_in(username)
        svc.record_event(
            db, svc.LOGIN_BLOCKED, "blocked", request=request, user=user, detail="inactive" if not user.is_active else "locked"
        )
        db.commit()
        raise _INVALID_CREDENTIALS
    if not verify_password(password, user.password_hash):
        svc.register_failure(db, user, request, svc.LOGIN_FAILURE, detail="wrong password")
        db.commit()
        raise _INVALID_CREDENTIALS

    if user.mfa_enabled:
        # Failure count is NOT reset here: otherwise a known password would allow unlimited code guesses.
        if not allow_mfa_challenge:
            svc.record_event(db, svc.LOGIN_BLOCKED, "blocked", request=request, user=user, detail="mfa required (form login)")
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="This account uses multi-factor authentication; sign in through POST /api/auth/login.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        challenge, expires_at = create_mfa_challenge_token(user.username, user.id, user.token_version or 0)
        svc.record_event(db, svc.MFA_CHALLENGE, "info", request=request, user=user)
        db.commit()
        return MfaChallengeResponse(challenge_token=challenge, expires_at=expires_at)
    return _token_response(db, user, request, mfa_verified=False)


@router.post(
    "/login",
    response_model=Union[TokenResponse, MfaChallengeResponse],
    responses={401: {"description": "Wrong credentials"}, 429: {"description": "Too many attempts"}},
)
def login(body: LoginRequest, request: Request, db: DbSession) -> Union[TokenResponse, MfaChallengeResponse]:
    """JSON login. Returns a token, or an MFA challenge when the account has MFA enabled."""
    return _authenticate(db, request, body.username, body.password, allow_mfa_challenge=True)


@router.post("/token", response_model=TokenResponse)
def token(
    form: Annotated[OAuth2PasswordRequestForm, Depends()],
    request: Request,
    db: DbSession,
) -> TokenResponse:
    """OAuth2 password-flow login (form-encoded), used by the OpenAPI 'Authorize' button. No MFA step."""
    if not form.username or len(form.username) > 64 or len(form.password) > 256:
        raise _INVALID_CREDENTIALS
    result = _authenticate(db, request, form.username, form.password, allow_mfa_challenge=False)
    assert isinstance(result, TokenResponse)
    return result


@router.post("/mfa/verify", response_model=TokenResponse, responses={401: {}, 429: {}})
def mfa_verify(body: MfaVerifyRequest, request: Request, db: DbSession) -> TokenResponse:
    """Second sign-in step: a TOTP code or an unused recovery code, with the challenge from /login."""
    if (body.code is None) == (body.recovery_code is None):
        raise HTTPException(status_code=422, detail="Provide exactly one of code or recovery_code.")
    try:
        claims = decode_mfa_challenge_token(body.challenge_token)
    except (TokenExpiredError, TokenInvalidError):
        svc.throttle_sign_in(db, request, None)
        raise _CHALLENGE_EXPIRED from None
    svc.throttle_sign_in(db, request, claims["sub"])
    user = db.get(AuthUser, claims.get("uid"))
    if (
        user is None
        or user.username != claims["sub"]
        or not user.is_active
        or not user.mfa_enabled
        or claims["ver"] != (user.token_version or 0)
        or db.get(RevokedToken, claims["jti"]) is not None
    ):
        raise _CHALLENGE_EXPIRED
    if svc.is_locked(user):
        svc.record_event(db, svc.LOGIN_BLOCKED, "blocked", request=request, user=user, detail="locked (mfa step)")
        db.commit()
        raise _INVALID_CODE
    try:
        factor = svc.verify_second_factor(db, user, body.code, body.recovery_code)
    except MfaUnavailableError:
        raise _mfa_unavailable() from None
    except SecretDecryptionError:
        svc.record_event(db, svc.MFA_FAILURE, "failure", request=request, user=user, detail="stored secret unreadable")
        db.commit()
        raise _mfa_unavailable() from None
    if factor is None:
        svc.register_failure(db, user, request, svc.MFA_FAILURE, detail="recovery code" if body.recovery_code else "totp")
        db.commit()
        raise _INVALID_CODE
    # The challenge is single-use: claim it before issuing a session (a concurrent second use fails here).
    if not svc.claim_token_id(db, claims["jti"], datetime.fromtimestamp(claims["exp"], timezone.utc).replace(tzinfo=None)):
        raise _CHALLENGE_EXPIRED
    svc.record_event(db, svc.MFA_SUCCESS, "success", request=request, user=user, detail=factor)
    if factor == "recovery_code":
        svc.record_event(
            db, svc.MFA_RECOVERY_CODE_USED, "info", request=request, user=user,
            detail=f"remaining={svc.remaining_recovery_codes(db, user)}",
        )
    return _token_response(db, user, request, mfa_verified=True)


@router.get("/me", response_model=InvestigatorOut)
def me(current: CurrentAccount) -> InvestigatorOut:
    """Return the authenticated investigator's profile and account-security state."""
    return investigator_out(current)


# ------------------------------------------------------------------ sessions
@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(ctx: CurrentAuth, request: Request, db: DbSession) -> Response:
    """Revoke the token used for this request (server-side; the token stops working immediately)."""
    if ctx.session is not None:
        session = db.get(AuthSession, ctx.session.id)
        svc.revoke_session(session, "logout")
    else:
        svc.revoke_token_id(db, ctx.claims["jti"], datetime.fromtimestamp(ctx.claims["exp"], timezone.utc).replace(tzinfo=None))
    svc.record_event(db, svc.LOGOUT, "success", request=request, user=ctx.user)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
def logout_all(ctx: CurrentAuth, request: Request, db: DbSession) -> Response:
    """Revoke every session of the current user, including this one."""
    user = db.get(AuthUser, ctx.user.id)
    count = svc.revoke_all_sessions(db, user, "logout_all")
    svc.record_event(db, svc.ALL_SESSIONS_REVOKED, "success", request=request, user=user, detail=f"sessions={count}")
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/sessions", response_model=SessionListResponse)
def list_sessions(ctx: CurrentAuth, db: DbSession) -> SessionListResponse:
    """The current user's active sessions (no tokens are returned)."""
    current_id = ctx.claims["jti"]
    return SessionListResponse(
        sessions=[
            SessionOut(
                id=s.id,
                created_at=_aware(s.created_at),
                expires_at=_aware(s.expires_at),
                client_ip=s.client_ip,
                user_agent=s.user_agent,
                mfa_verified=bool(s.mfa_verified),
                current=s.id == current_id,
            )
            for s in svc.active_sessions(db, ctx.user)
        ]
    )


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_own_session(session_id: str, ctx: CurrentAuth, request: Request, db: DbSession) -> Response:
    session = db.get(AuthSession, session_id[:64])
    if session is None or session.user_id != ctx.user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found.")
    svc.revoke_session(session, "user_revoked")
    svc.record_event(db, svc.SESSION_REVOKED, "success", request=request, user=ctx.user)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ password
def _reauthenticate(db: Session, request: Request, user: AuthUser, password: str) -> None:
    """Confirm the current password for a sensitive change; failures count toward lockout."""
    svc.throttle_sign_in(db, request, user.username)
    if svc.is_locked(user):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is temporarily locked. Try again later.")
    if not verify_password(password, user.password_hash):
        svc.register_failure(db, user, request, svc.REAUTH_FAILURE, detail="wrong password")
        db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Current password is incorrect.")


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(body: PasswordChangeRequest, ctx: CurrentAuth, request: Request, db: DbSession) -> Response:
    """Change your password. Every session, including this one, is signed out."""
    user = db.get(AuthUser, ctx.user.id)
    _reauthenticate(db, request, user, body.current_password)
    problem = svc.password_policy_error(body.new_password, user.username)
    if problem is None and verify_password(body.new_password, user.password_hash):
        problem = "New password must differ from the current one."
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    from app.data.seed_db import hash_password

    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    user.password_changed_at = svc.utcnow()
    svc.unlock(user)
    svc.revoke_all_sessions(db, user, "password_changed")
    svc.record_event(db, svc.PASSWORD_CHANGED, "success", request=request, user=user)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ------------------------------------------------------------------ MFA management
@router.get("/mfa", response_model=MfaStatusResponse)
def mfa_status(user: CurrentAccount, db: DbSession) -> MfaStatusResponse:
    return MfaStatusResponse(
        mfa_enabled=bool(user.mfa_enabled),
        setup_pending=bool(user.mfa_pending_secret_encrypted) and not user.mfa_enabled,
        required_for_role=user.role in settings.mfa_required_role_set,
        recovery_codes_remaining=svc.remaining_recovery_codes(db, user) if user.mfa_enabled else 0,
    )


@router.post("/mfa/setup", response_model=MfaSetupResponse)
def mfa_setup(body: PasswordConfirmRequest, ctx: CurrentAuth, request: Request, db: DbSession) -> MfaSetupResponse:
    """Start enrolment (password required). The secret is shown once; confirm with POST /mfa/enable."""
    user = db.get(AuthUser, ctx.user.id)
    if user.mfa_enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="MFA is already enabled. Disable it first to re-enrol.")
    _reauthenticate(db, request, user, body.password)
    try:
        secret, uri = svc.begin_mfa_setup(user)
    except MfaUnavailableError:
        raise _mfa_unavailable() from None
    svc.record_event(db, svc.MFA_SETUP_STARTED, "info", request=request, user=user)
    db.commit()
    return MfaSetupResponse(secret=secret, otpauth_uri=uri, issuer=settings.mfa_issuer, account_name=user.username)


@router.post("/mfa/enable", response_model=RecoveryCodesResponse)
def mfa_enable(body: MfaCodeRequest, ctx: CurrentAuth, request: Request, db: DbSession) -> RecoveryCodesResponse:
    """Confirm enrolment with a code from the authenticator app. Returns recovery codes once."""
    user = db.get(AuthUser, ctx.user.id)
    if user.mfa_enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="MFA is already enabled.")
    if not user.mfa_pending_secret_encrypted:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Start MFA setup first.")
    svc.throttle_sign_in(db, request, user.username)
    try:
        ok = svc.verify_totp_for(db, user, body.code, pending=True)
    except (MfaUnavailableError, SecretDecryptionError):
        raise _mfa_unavailable() from None
    if not ok:
        svc.register_failure(db, user, request, svc.MFA_FAILURE, detail="enrolment code")
        db.commit()
        raise _INVALID_CODE
    user.mfa_secret_encrypted = user.mfa_pending_secret_encrypted
    user.mfa_pending_secret_encrypted = None
    user.mfa_enabled = True
    codes = svc.replace_recovery_codes(db, user)
    if ctx.session is not None:
        db.get(AuthSession, ctx.session.id).mfa_verified = True
    svc.record_event(db, svc.MFA_ENABLED, "success", request=request, user=user)
    db.commit()
    return RecoveryCodesResponse(recovery_codes=codes)


def _confirm_password_and_factor(db: Session, request: Request, user: AuthUser, body: MfaProtectedRequest) -> None:
    if (body.code is None) == (body.recovery_code is None):
        raise HTTPException(status_code=422, detail="Provide exactly one of code or recovery_code.")
    if not user.mfa_enabled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="MFA is not enabled.")
    _reauthenticate(db, request, user, body.password)
    try:
        factor = svc.verify_second_factor(db, user, body.code, body.recovery_code)
    except (MfaUnavailableError, SecretDecryptionError):
        raise _mfa_unavailable() from None
    if factor is None:
        svc.register_failure(db, user, request, svc.MFA_FAILURE, detail="confirmation code")
        db.commit()
        raise _INVALID_CODE


@router.post("/mfa/disable", status_code=status.HTTP_204_NO_CONTENT)
def mfa_disable(body: MfaProtectedRequest, ctx: CurrentAuth, request: Request, db: DbSession) -> Response:
    """Turn MFA off (password and a code required). Every session is signed out."""
    user = db.get(AuthUser, ctx.user.id)
    if user.role in settings.mfa_required_role_set:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="MFA is required for your role and cannot be disabled.")
    _confirm_password_and_factor(db, request, user, body)
    svc.clear_mfa(db, user)
    svc.revoke_all_sessions(db, user, "mfa_disabled")
    svc.record_event(db, svc.MFA_DISABLED, "success", request=request, user=user)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/mfa/recovery-codes", response_model=RecoveryCodesResponse)
def mfa_regenerate_recovery_codes(body: MfaProtectedRequest, ctx: CurrentAuth, request: Request, db: DbSession) -> RecoveryCodesResponse:
    """Replace all recovery codes (password and a code required). Old codes stop working."""
    user = db.get(AuthUser, ctx.user.id)
    _confirm_password_and_factor(db, request, user, body)
    codes = svc.replace_recovery_codes(db, user)
    svc.record_event(db, svc.MFA_RECOVERY_CODES_REGENERATED, "success", request=request, user=user)
    db.commit()
    return RecoveryCodesResponse(recovery_codes=codes)

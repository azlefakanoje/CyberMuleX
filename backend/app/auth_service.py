"""Authentication services: sessions, revocation, lockout, throttling, password policy, MFA, audit events.

Nothing here logs or stores passwords, tokens, TOTP secrets in plain text, or recovery codes.
All timestamps are naive UTC, like the rest of the workflow tables.

Concurrency: the failure counter, the TOTP replay guard, recovery codes and MFA challenges are claimed with
single atomic SQL statements (conditional UPDATE / primary-key INSERT), not read-modify-write in Python, so
two simultaneous requests cannot both use the same code or lose a failed attempt. The database serialises
them (row lock on PostgreSQL, write lock on SQLite). Sessions use autoflush=False, so these statements also
keep later queries in the same request consistent.
"""
from __future__ import annotations

import ipaddress
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

from fastapi import HTTPException, Request, status
from sqlalchemy import or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from app import totp
from app.config import settings
from app.models import AuthEvent, AuthSession, AuthUser, MfaRecoveryCode, RevokedToken
from app.rate_limit import LimitResult, sign_in_limiter
from app.secret_box import decrypt_secret, encrypt_secret, recovery_code_pepper
from app.security import create_access_token, new_token_id

logger = logging.getLogger("cybermulex.auth")

BCRYPT_MAX_BYTES = 72  # bcrypt ignores everything after 72 bytes; refuse longer new passwords instead
CLIENT_IP_MAX = 64  # width of auth_sessions.client_ip / auth_events.client_ip

# ---- audit event types ----
LOGIN_SUCCESS = "LOGIN_SUCCESS"
LOGIN_FAILURE = "LOGIN_FAILURE"
LOGIN_BLOCKED = "LOGIN_BLOCKED"  # locked or inactive account
RATE_LIMITED = "RATE_LIMITED"
ACCOUNT_LOCKED = "ACCOUNT_LOCKED"
ACCOUNT_UNLOCKED = "ACCOUNT_UNLOCKED"
MFA_CHALLENGE = "MFA_CHALLENGE"
MFA_SUCCESS = "MFA_SUCCESS"
MFA_FAILURE = "MFA_FAILURE"
MFA_RECOVERY_CODE_USED = "MFA_RECOVERY_CODE_USED"
MFA_SETUP_STARTED = "MFA_SETUP_STARTED"
MFA_ENABLED = "MFA_ENABLED"
MFA_DISABLED = "MFA_DISABLED"
MFA_RESET = "MFA_RESET"
MFA_RECOVERY_CODES_REGENERATED = "MFA_RECOVERY_CODES_REGENERATED"
REAUTH_FAILURE = "REAUTH_FAILURE"
LOGOUT = "LOGOUT"
SESSION_REVOKED = "SESSION_REVOKED"
ALL_SESSIONS_REVOKED = "ALL_SESSIONS_REVOKED"
PASSWORD_CHANGED = "PASSWORD_CHANGED"
PASSWORD_RESET = "PASSWORD_RESET"
USER_CREATED = "USER_CREATED"
USER_UPDATED = "USER_UPDATED"


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ------------------------------------------------------------------ request metadata
def _bounded_host(host: Optional[str]) -> Optional[str]:
    """A normalised IP address, or (for anything else) the value cut to the column width.

    With --forwarded-allow-ips '*' uvicorn takes the client host verbatim from the leftmost X-Forwarded-For
    entry, which the client controls. PostgreSQL rejects strings longer than VARCHAR(64), which would fail the
    commit that records a failed attempt, so the value must be bounded before it is stored.
    """
    if not host:
        return None
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return host[:CLIENT_IP_MAX]


def client_ip(request: Optional[Request]) -> Optional[str]:
    """Client address for throttling and audit; see Settings.auth_trusted_proxy_hops."""
    if request is None:
        return None
    hops = settings.auth_trusted_proxy_hops
    if hops:
        forwarded = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
        if len(forwarded) >= hops:
            candidate = forwarded[-hops]
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                pass
    return _bounded_host(request.client.host) if request.client else None


def user_agent(request: Optional[Request]) -> Optional[str]:
    if request is None:
        return None
    ua = request.headers.get("user-agent")
    return ua[:200] if ua else None


def record_event(
    db: Session,
    event_type: str,
    outcome: str,
    *,
    request: Optional[Request] = None,
    user: Optional[AuthUser] = None,
    username: Optional[str] = None,
    actor: Optional[AuthUser] = None,
    detail: str = "",
) -> None:
    """Add an audit event to the session (the caller commits). `detail` must never contain secrets."""
    name = user.username if user is not None else username
    db.add(
        AuthEvent(
            created_at=utcnow(),
            event_type=event_type,
            outcome=outcome,
            user_id=user.id if user is not None else None,
            username=name[:64] if name else None,
            actor_user_id=actor.id if actor is not None else None,
            client_ip=client_ip(request),
            user_agent=user_agent(request),
            detail=detail[:300],
        )
    )
    logger.info(
        "auth event %s outcome=%s user=%s actor=%s",
        event_type,
        outcome,
        (name or "-")[:64],
        actor.username if actor is not None else "-",
    )


def _too_many(retry_after: int) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Too many sign-in attempts. Try again later.",
        headers={"Retry-After": str(retry_after)},
    )


# ------------------------------------------------------------------ throttling
def throttle_sign_in(db: Session, request: Request, username: Optional[str]) -> None:
    """Per-IP limit on all attempts and per-username limit on failures. Raises 429 when exceeded."""
    ip = client_ip(request) or "unknown"
    ip_result = sign_in_limiter.hit(
        f"ip:{ip}", settings.auth_rate_limit_ip_attempts, settings.auth_rate_limit_ip_window_seconds
    )
    user_result = LimitResult(True, 0, False)
    if username:
        user_result = sign_in_limiter.check(
            f"user:{username.strip().lower()}",
            settings.auth_rate_limit_username_failures,
            settings.auth_rate_limit_username_window_seconds,
        )
    for result, scope in ((ip_result, "ip"), (user_result, "username")):
        if not result.allowed:
            if result.newly_blocked:  # audit once per blocking period, so a flood cannot fill the table
                record_event(db, RATE_LIMITED, "blocked", request=request, username=username, detail=f"limit={scope}")
                db.commit()
            raise _too_many(result.retry_after)


def note_failed_sign_in(username: Optional[str]) -> None:
    if username:
        sign_in_limiter.record(f"user:{username.strip().lower()}", settings.auth_rate_limit_username_window_seconds)


# ------------------------------------------------------------------ lockout
def is_locked(user: AuthUser, now: Optional[datetime] = None) -> bool:
    return user.locked_until is not None and user.locked_until > (now or utcnow())


def register_failure(db: Session, user: AuthUser, request: Optional[Request], event_type: str, detail: str = "") -> None:
    """Count a failed password/MFA attempt; lock the account at the threshold. The caller commits."""
    now = utcnow()
    # An expired lock starts a fresh count.
    expired = db.execute(
        update(AuthUser)
        .where(AuthUser.id == user.id, AuthUser.locked_until.is_not(None), AuthUser.locked_until <= now)
        .values(locked_until=None, failed_login_count=0)
        .execution_options(synchronize_session=False)
    ).rowcount
    if expired:
        set_committed_value(user, "locked_until", None)
    # Increment in SQL: concurrent failures are all counted (no lost update).
    count = db.execute(
        update(AuthUser)
        .where(AuthUser.id == user.id)
        .values(failed_login_count=AuthUser.failed_login_count + 1)
        .returning(AuthUser.failed_login_count)
        .execution_options(synchronize_session=False)
    ).scalar_one()
    set_committed_value(user, "failed_login_count", count)
    record_event(db, event_type, "failure", request=request, user=user, detail=detail)
    if count >= settings.auth_lockout_threshold:
        user.locked_until = now + timedelta(minutes=settings.auth_lockout_minutes)
        user.failed_login_count = 0
        record_event(
            db, ACCOUNT_LOCKED, "blocked", request=request, user=user, detail=f"minutes={settings.auth_lockout_minutes}"
        )
    note_failed_sign_in(user.username)


def register_success(user: AuthUser) -> None:
    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = utcnow()


def unlock(user: AuthUser) -> None:
    user.failed_login_count = 0
    user.locked_until = None


# ------------------------------------------------------------------ password policy
def password_policy_error(password: str, username: str) -> Optional[str]:
    if len(password) < settings.password_min_length:
        return f"Password must be at least {settings.password_min_length} characters."
    if len(password.encode("utf-8")) > BCRYPT_MAX_BYTES:
        return f"Password must be at most {BCRYPT_MAX_BYTES} bytes."
    if password.strip() != password:
        return "Password must not start or end with spaces."
    if username and username.lower() in password.lower():
        return "Password must not contain the username."
    if len(set(password)) < 4:
        return "Password is too repetitive."
    return None


# ------------------------------------------------------------------ sessions & revocation
@dataclass
class IssuedSession:
    token: str
    expires_at: datetime  # aware UTC
    session: AuthSession


def issue_session(db: Session, user: AuthUser, request: Optional[Request], *, mfa_verified: bool) -> IssuedSession:
    """Create a server-side session and an access token bound to it (jti = session id). Caller commits."""
    jti = new_token_id()
    token, expires_at = create_access_token(
        user.username, user.id, user.role, jti=jti, token_version=user.token_version or 0
    )
    session = AuthSession(
        id=jti,
        user_id=user.id,
        created_at=utcnow(),
        expires_at=expires_at.replace(tzinfo=None),
        client_ip=client_ip(request),
        user_agent=user_agent(request),
        mfa_verified=mfa_verified,
    )
    db.add(session)
    return IssuedSession(token, expires_at, session)


def revoke_session(session: AuthSession, reason: str) -> None:
    if session.revoked_at is None:
        session.revoked_at = utcnow()
        session.revoked_reason = reason[:32]


def claim_token_id(db: Session, jti: str, expires_at: datetime) -> bool:
    """Denylist a single-use token (an MFA challenge) now. False if another request already used it.

    The INSERT is flushed immediately: the primary key makes a concurrent second use fail here, before any
    session is issued. On False the transaction has been rolled back.
    """
    if db.get(RevokedToken, jti) is not None:
        return False
    db.add(RevokedToken(jti=jti, expires_at=expires_at, revoked_at=utcnow()))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return False
    return True


def revoke_token_id(db: Session, jti: str, expires_at: datetime) -> None:
    """Denylist a token that has no session row (e.g. a used MFA challenge)."""
    if db.get(RevokedToken, jti) is None:
        db.add(RevokedToken(jti=jti, expires_at=expires_at, revoked_at=utcnow()))


def revoke_all_sessions(db: Session, user: AuthUser, reason: str) -> int:
    """Invalidate every token of the user (token_version bump) and mark open sessions revoked."""
    user.token_version = (user.token_version or 0) + 1
    result = db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=utcnow(), revoked_reason=reason[:32])
    )
    return result.rowcount or 0


def active_sessions(db: Session, user: AuthUser) -> List[AuthSession]:
    now = utcnow()
    return list(
        db.scalars(
            select(AuthSession)
            .where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None), AuthSession.expires_at > now)
            .order_by(AuthSession.created_at.desc())
        )
    )


def purge_expired(db: Session) -> None:
    """Remove denylist entries and sessions that can no longer be used (housekeeping at sign-in)."""
    now = utcnow()
    db.query(RevokedToken).filter(RevokedToken.expires_at < now).delete(synchronize_session=False)
    db.query(AuthSession).filter(AuthSession.expires_at < now - timedelta(days=30)).delete(synchronize_session=False)


# ------------------------------------------------------------------ restricted sessions
def mfa_enrollment_required(user: AuthUser) -> bool:
    return user.role in settings.mfa_required_role_set and not user.mfa_enabled


def restriction(user: AuthUser) -> Optional[str]:
    """Why this user may only use account-security endpoints right now, or None."""
    if user.must_change_password:
        return "password_change_required"
    if mfa_enrollment_required(user):
        return "mfa_enrollment_required"
    return None


# ------------------------------------------------------------------ MFA
def begin_mfa_setup(user: AuthUser) -> Tuple[str, str]:
    """Store a new pending TOTP secret (encrypted). Returns (secret, otpauth URI) to show once."""
    secret = totp.new_secret()
    user.mfa_pending_secret_encrypted = encrypt_secret(secret)
    return secret, totp.provisioning_uri(secret, user.username, settings.mfa_issuer)


def replace_recovery_codes(db: Session, user: AuthUser) -> List[str]:
    """Delete old codes and create new ones. Returns the plain codes to show once (never stored)."""
    db.query(MfaRecoveryCode).filter(MfaRecoveryCode.user_id == user.id).delete(synchronize_session=False)
    codes = totp.new_recovery_codes()
    pepper = recovery_code_pepper()
    now = utcnow()
    for code in codes:
        db.add(MfaRecoveryCode(user_id=user.id, code_hash=totp.hash_recovery_code(code, pepper), created_at=now))
    return codes


def clear_mfa(db: Session, user: AuthUser) -> None:
    user.mfa_enabled = False
    user.mfa_secret_encrypted = None
    user.mfa_pending_secret_encrypted = None
    user.mfa_last_used_step = None
    db.query(MfaRecoveryCode).filter(MfaRecoveryCode.user_id == user.id).delete(synchronize_session=False)


def verify_totp_for(db: Session, user: AuthUser, code: str, *, pending: bool = False) -> bool:
    """Check a TOTP code against the user's (pending) secret; on success claim its step (replay guard).

    The step is claimed with a conditional UPDATE, so of two concurrent requests with the same code only
    one succeeds.
    """
    encrypted = user.mfa_pending_secret_encrypted if pending else user.mfa_secret_encrypted
    if not encrypted:
        return False
    step = totp.verify(decrypt_secret(encrypted), code, last_used_step=user.mfa_last_used_step)
    if step is None:
        return False
    claimed = db.execute(
        update(AuthUser)
        .where(
            AuthUser.id == user.id,
            or_(AuthUser.mfa_last_used_step.is_(None), AuthUser.mfa_last_used_step < step),
        )
        .values(mfa_last_used_step=step)
        .execution_options(synchronize_session=False)
    ).rowcount
    if claimed != 1:
        return False
    set_committed_value(user, "mfa_last_used_step", step)
    return True


def consume_recovery_code(db: Session, user: AuthUser, code: str) -> bool:
    digest = totp.hash_recovery_code(code, recovery_code_pepper())
    row = db.scalars(
        select(MfaRecoveryCode).where(
            MfaRecoveryCode.user_id == user.id, MfaRecoveryCode.code_hash == digest, MfaRecoveryCode.used_at.is_(None)
        )
    ).first()
    if row is None:
        return False
    now = utcnow()
    claimed = db.execute(
        update(MfaRecoveryCode)
        .where(MfaRecoveryCode.id == row.id, MfaRecoveryCode.used_at.is_(None))
        .values(used_at=now)
        .execution_options(synchronize_session=False)
    ).rowcount
    if claimed != 1:
        return False
    set_committed_value(row, "used_at", now)
    return True


def remaining_recovery_codes(db: Session, user: AuthUser) -> int:
    return db.query(MfaRecoveryCode).filter(MfaRecoveryCode.user_id == user.id, MfaRecoveryCode.used_at.is_(None)).count()


def verify_second_factor(db: Session, user: AuthUser, code: Optional[str], recovery_code: Optional[str]) -> Optional[str]:
    """Return "totp" or "recovery_code" when the provided factor is valid, else None."""
    if code and verify_totp_for(db, user, code):
        return "totp"
    if recovery_code and consume_recovery_code(db, user, recovery_code):
        return "recovery_code"
    return None

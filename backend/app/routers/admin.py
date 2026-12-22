"""Account administration (role `admin`): users, roles, activation, password resets, MFA resets,
session revocation, and the authentication audit trail.

Administrators set *temporary* passwords; the user must change them at next sign-in. No endpoint ever
returns a password hash, token, MFA secret or recovery code.
"""
from __future__ import annotations

from datetime import timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import auth_service as svc
from app.data.seed_db import hash_password
from app.dependencies import DbSession, require_permission
from app.models import AuthEvent, AuthSession, AuthUser
from app.permissions import AUDIT_READ, ROLE_LABELS, ROLES, USERS_MANAGE
from app.schemas import (
    AdminPasswordReset,
    AdminUserCreate,
    AdminUserListResponse,
    AdminUserOut,
    AdminUserUpdate,
    AuthEventListResponse,
    AuthEventOut,
)

router = APIRouter(prefix="/api/admin", tags=["admin"])

Admin = require_permission(USERS_MANAGE)
Auditor = require_permission(AUDIT_READ)


def _aware(value):
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


def _user_out(db: Session, user: AuthUser) -> AdminUserOut:
    now = svc.utcnow()
    active = db.scalar(
        select(func.count()).select_from(AuthSession).where(
            AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None), AuthSession.expires_at > now
        )
    )
    return AdminUserOut(
        id=user.id,
        username=user.username,
        full_name=user.full_name,
        role=user.role,
        is_active=bool(user.is_active),
        must_change_password=bool(user.must_change_password),
        mfa_enabled=bool(user.mfa_enabled),
        locked=svc.is_locked(user),
        locked_until=_aware(user.locked_until) if svc.is_locked(user) else None,
        last_login_at=_aware(user.last_login_at),
        created_at=_aware(user.created_at),
        active_sessions=int(active or 0),
    )


def _get_user(db: Session, user_id: int) -> AuthUser:
    user = db.get(AuthUser, user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    return user


def _check_role(role: str) -> None:
    if role not in ROLES:
        raise HTTPException(status_code=422, detail=f"Unknown role. Choose one of: {', '.join(ROLES)}.")


def _check_password(password: str, username: str) -> None:
    problem = svc.password_policy_error(password, username)
    if problem:
        raise HTTPException(status_code=422, detail=problem)


def _active_admin_count(db: Session, excluding: Optional[int] = None) -> int:
    q = select(func.count()).select_from(AuthUser).where(AuthUser.role == "admin", AuthUser.is_active.is_(True))
    if excluding is not None:
        q = q.where(AuthUser.id != excluding)
    return int(db.scalar(q) or 0)


@router.get("/users", response_model=AdminUserListResponse)
def list_users(db: DbSession, _: AuthUser = Depends(Admin)) -> AdminUserListResponse:
    users = db.scalars(select(AuthUser).order_by(AuthUser.username)).all()
    return AdminUserListResponse(
        users=[_user_out(db, u) for u in users],
        roles=[{"role": r, "label": ROLE_LABELS[r]} for r in ROLES],
    )


@router.post("/users", response_model=AdminUserOut, status_code=status.HTTP_201_CREATED)
def create_user(body: AdminUserCreate, request: Request, db: DbSession, actor: AuthUser = Depends(Admin)) -> AdminUserOut:
    _check_role(body.role)
    if db.scalar(select(AuthUser).where(func.lower(AuthUser.username) == body.username.lower())) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already exists.")
    _check_password(body.temporary_password, body.username)
    user = AuthUser(
        username=body.username,
        full_name=body.full_name.strip(),
        password_hash=hash_password(body.temporary_password),
        role=body.role,
        is_active=True,
        must_change_password=True,
        token_version=0,
        failed_login_count=0,
        mfa_enabled=False,
    )
    db.add(user)
    db.flush()
    svc.record_event(db, svc.USER_CREATED, "success", request=request, user=user, actor=actor, detail=f"role={body.role}")
    db.commit()
    return _user_out(db, user)


@router.patch("/users/{user_id}", response_model=AdminUserOut)
def update_user(user_id: int, body: AdminUserUpdate, request: Request, db: DbSession, actor: AuthUser = Depends(Admin)) -> AdminUserOut:
    user = _get_user(db, user_id)
    changes = []
    if body.role is not None and body.role != user.role:
        _check_role(body.role)
        if user.role == "admin" and _active_admin_count(db, excluding=user.id) == 0:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="At least one active administrator must remain.")
        changes.append(f"role {user.role}->{body.role}")
        user.role = body.role
    if body.is_active is not None and body.is_active != bool(user.is_active):
        if not body.is_active and user.role == "admin" and _active_admin_count(db, excluding=user.id) == 0:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="At least one active administrator must remain.")
        changes.append("activated" if body.is_active else "deactivated")
        user.is_active = body.is_active
    if body.full_name is not None and body.full_name.strip() != user.full_name:
        changes.append("name changed")
        user.full_name = body.full_name.strip()
    if any(c.startswith(("role", "deactivated")) for c in changes):
        svc.revoke_all_sessions(db, user, "admin_update")  # new rights apply from the next sign-in
    if changes:
        svc.record_event(db, svc.USER_UPDATED, "success", request=request, user=user, actor=actor, detail="; ".join(changes))
        db.commit()
    return _user_out(db, user)


@router.post("/users/{user_id}/reset-password", response_model=AdminUserOut)
def reset_password(user_id: int, body: AdminPasswordReset, request: Request, db: DbSession, actor: AuthUser = Depends(Admin)) -> AdminUserOut:
    user = _get_user(db, user_id)
    _check_password(body.temporary_password, user.username)
    user.password_hash = hash_password(body.temporary_password)
    user.must_change_password = True
    user.password_changed_at = svc.utcnow()
    svc.unlock(user)
    svc.revoke_all_sessions(db, user, "password_reset")
    svc.record_event(db, svc.PASSWORD_RESET, "success", request=request, user=user, actor=actor)
    db.commit()
    return _user_out(db, user)


@router.post("/users/{user_id}/unlock", response_model=AdminUserOut)
def unlock_user(user_id: int, request: Request, db: DbSession, actor: AuthUser = Depends(Admin)) -> AdminUserOut:
    user = _get_user(db, user_id)
    svc.unlock(user)
    svc.record_event(db, svc.ACCOUNT_UNLOCKED, "success", request=request, user=user, actor=actor)
    db.commit()
    return _user_out(db, user)


@router.post("/users/{user_id}/reset-mfa", response_model=AdminUserOut)
def reset_mfa(user_id: int, request: Request, db: DbSession, actor: AuthUser = Depends(Admin)) -> AdminUserOut:
    """For a user who lost their authenticator and recovery codes. They re-enrol at next sign-in."""
    user = _get_user(db, user_id)
    svc.clear_mfa(db, user)
    svc.revoke_all_sessions(db, user, "mfa_reset")
    svc.record_event(db, svc.MFA_RESET, "success", request=request, user=user, actor=actor)
    db.commit()
    return _user_out(db, user)


@router.post("/users/{user_id}/revoke-sessions", response_model=AdminUserOut)
def revoke_sessions(user_id: int, request: Request, db: DbSession, actor: AuthUser = Depends(Admin)) -> AdminUserOut:
    user = _get_user(db, user_id)
    count = svc.revoke_all_sessions(db, user, "admin_revoked")
    svc.record_event(db, svc.ALL_SESSIONS_REVOKED, "success", request=request, user=user, actor=actor, detail=f"sessions={count}")
    db.commit()
    return _user_out(db, user)


@router.get("/auth-events", response_model=AuthEventListResponse)
def list_auth_events(
    db: DbSession,
    _: AuthUser = Depends(Auditor),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user_id: Optional[int] = Query(None, ge=1),
    event_type: Optional[str] = Query(None, max_length=40, pattern=r"^[A-Z_]+$"),
    outcome: Optional[str] = Query(None, pattern=r"^(success|failure|blocked|info)$"),
) -> AuthEventListResponse:
    q = select(AuthEvent)
    if user_id is not None:
        q = q.where(AuthEvent.user_id == user_id)
    if event_type:
        q = q.where(AuthEvent.event_type == event_type)
    if outcome:
        q = q.where(AuthEvent.outcome == outcome)
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = db.scalars(q.order_by(AuthEvent.created_at.desc(), AuthEvent.id.desc()).limit(limit).offset(offset)).all()
    events = []
    for r in rows:
        out = AuthEventOut.model_validate(r)
        out.created_at = _aware(r.created_at)
        events.append(out)
    return AuthEventListResponse(events=events, total=total)

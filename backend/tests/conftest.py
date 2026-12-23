"""Shared fixtures: provisioning of the test-owned account (see tests/accounts.py)."""
from __future__ import annotations

import secrets
from typing import Iterator

import pytest
from sqlalchemy import delete, func, or_, select

from tests.accounts import TEST_LEAD, ProvisionedAccount


@pytest.fixture(scope="session")
def test_lead_account() -> Iterator[ProvisionedAccount]:
    """Create TEST_LEAD in the configured database for this run; remove it and its traces afterwards."""
    from app.data.seed_db import hash_password
    from app.database import SessionLocal, create_tables, engine
    from app.migrations import apply_migrations
    from app.models import AuthEvent, AuthSession, AuthUser, CaseActivity, CaseNote, MfaRecoveryCode

    # Same steps as app startup (idempotent), so the account table has its current columns.
    create_tables()
    apply_migrations(engine)
    with SessionLocal() as db:
        db.add(
            AuthUser(
                username=TEST_LEAD.username,
                full_name=TEST_LEAD.full_name,
                role=TEST_LEAD.role,
                password_hash=hash_password(TEST_LEAD.password),
                is_active=True,
                must_change_password=False,
                token_version=0,
                failed_login_count=0,
                mfa_enabled=False,
            )
        )
        db.commit()
    try:
        yield TEST_LEAD
    finally:
        with SessionLocal() as db:
            user = db.scalar(select(AuthUser).where(AuthUser.username == TEST_LEAD.username))
            if user is not None:
                db.execute(delete(AuthEvent).where(or_(AuthEvent.user_id == user.id, AuthEvent.username == user.username)))
                db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
                db.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))
                referenced = db.scalar(select(func.count()).select_from(CaseNote).where(CaseNote.author_id == user.id)) or db.scalar(
                    select(func.count()).select_from(CaseActivity).where(CaseActivity.actor_id == user.id)
                )
                if referenced:
                    # Investigation history must keep its author: disable the account instead of deleting it.
                    user.is_active = False
                    user.password_hash = hash_password(secrets.token_urlsafe(32))  # unusable, unknown to anyone
                    user.token_version = (user.token_version or 0) + 1
                else:
                    db.delete(user)
            db.commit()

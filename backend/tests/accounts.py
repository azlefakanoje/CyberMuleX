"""Test-owned accounts for the tests that run against the configured database.

These tests never sign in as a real local account (such as `analyst`) and never use the demo password from
`.env`. Each pytest run gets its own lead investigator with a random username suffix and a random password.
The password lives only in this process's memory: it is not printed, logged or written anywhere except as a
bcrypt hash in the test database. `conftest.py` creates the account before the first test that needs it and
removes it, with its sessions and audit events, at the end of the run.
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ProvisionedAccount:
    username: str
    full_name: str
    role: str
    password: str = field(repr=False)  # never shown in assertion output or reprs


# Mixed case and digits are fixed so case-sensitivity checks (e.g. password.lower()) always differ.
TEST_LEAD = ProvisionedAccount(
    username=f"pytest-lead-{secrets.token_hex(6)}",
    full_name="Pytest Lead Investigator",
    role="lead_investigator",  # same role as the demo account the tests used before
    password=f"Pt-{secrets.token_urlsafe(24)}-Q7",
)


def provisioned_lead_id() -> int:
    """Database id of TEST_LEAD in the configured database (provisioned by the `test_lead_account` fixture)."""
    from sqlalchemy import select

    from app.database import SessionLocal
    from app.models import AuthUser

    with SessionLocal() as db:
        return db.scalar(select(AuthUser.id).where(AuthUser.username == TEST_LEAD.username))

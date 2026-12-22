"""Roles and the permissions each one grants. The backend enforces these on every route.

The investigation roles keep their previous rights: investigators and lead investigators may change
case status and add notes, and only lead investigators may close a case; auditors read only.
Administrators manage accounts and read the authentication audit trail, and can read cases, but
cannot change investigations.
"""
from __future__ import annotations

from typing import Dict, FrozenSet, Tuple

CASES_READ = "cases:read"
WORKFLOW_WRITE = "workflow:write"
CASES_CLOSE = "cases:close"
USERS_MANAGE = "users:manage"
AUDIT_READ = "audit:read"

ROLE_PERMISSIONS: Dict[str, FrozenSet[str]] = {
    "admin": frozenset({CASES_READ, USERS_MANAGE, AUDIT_READ}),
    "lead_investigator": frozenset({CASES_READ, WORKFLOW_WRITE, CASES_CLOSE}),
    "investigator": frozenset({CASES_READ, WORKFLOW_WRITE}),
    "auditor": frozenset({CASES_READ}),
}
ROLES: Tuple[str, ...] = tuple(ROLE_PERMISSIONS)

ROLE_LABELS: Dict[str, str] = {
    "admin": "Administrator",
    "lead_investigator": "Lead investigator",
    "investigator": "Investigator",
    "auditor": "Auditor (read-only)",
}


def permissions_for(role: str) -> FrozenSet[str]:
    """Unknown roles get no permissions (deny by default)."""
    return ROLE_PERMISSIONS.get(role, frozenset())


def has_permission(role: str, permission: str) -> bool:
    return permission in permissions_for(role)


def roles_with(permission: str) -> FrozenSet[str]:
    return frozenset(role for role, perms in ROLE_PERMISSIONS.items() if permission in perms)

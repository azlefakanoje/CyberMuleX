"""Investigation case lifecycle: statuses, permitted transitions and who may perform them.

Only the case's *investigation status* changes here. Response actions (Block/Hold/…) stay
simulated and display-only; nothing in this module touches accounts, transactions or banks.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, Optional, Tuple

from app.permissions import CASES_CLOSE, WORKFLOW_WRITE, roles_with

OPEN = "OPEN"
UNDER_INVESTIGATION = "UNDER_INVESTIGATION"
ESCALATED = "ESCALATED"
RESOLVED = "RESOLVED"
CLOSED = "CLOSED"

CASE_STATUSES: Tuple[str, ...] = (OPEN, UNDER_INVESTIGATION, ESCALATED, RESOLVED, CLOSED)

STATUS_LABELS: Dict[str, str] = {
    OPEN: "Open",
    UNDER_INVESTIGATION: "Under investigation",
    ESCALATED: "Escalated",
    RESOLVED: "Resolved",
    CLOSED: "Closed",
}

# Directed lifecycle. CLOSED is terminal; a resolved case can be reopened for investigation.
TRANSITIONS: Dict[str, Tuple[str, ...]] = {
    OPEN: (UNDER_INVESTIGATION, ESCALATED),
    UNDER_INVESTIGATION: (ESCALATED, RESOLVED),
    ESCALATED: (UNDER_INVESTIGATION, RESOLVED),
    RESOLVED: (UNDER_INVESTIGATION, CLOSED),
    CLOSED: (),
}

# Roles allowed to change status and write notes; closing a case additionally needs a lead.
WORKFLOW_ROLES = roles_with(WORKFLOW_WRITE)  # investigator, lead_investigator
CLOSE_ROLES = roles_with(CASES_CLOSE)  # lead_investigator

ACTIVITY_STATUS_CHANGE = "STATUS_CHANGE"
ACTIVITY_NOTE_ADDED = "NOTE_ADDED"

REASON_MAX_LENGTH = 1000
NOTE_MAX_LENGTH = 4000
NOTE_EXCERPT_LENGTH = 140


def allowed_targets(current: str) -> Tuple[str, ...]:
    """Statuses reachable from `current`; unknown (legacy) statuses have none."""
    return TRANSITIONS.get(current, ())


def reason_required(current: str, target: str) -> bool:
    """Escalating, resolving, closing and reopening must be justified."""
    return target in (ESCALATED, RESOLVED, CLOSED) or (current == RESOLVED and target == UNDER_INVESTIGATION)


def can_write(role: str) -> bool:
    return role in WORKFLOW_ROLES


def role_permits(role: str, target: str) -> bool:
    if not can_write(role):
        return False
    return role in CLOSE_ROLES if target == CLOSED else True


def transition_error(current: str, target: str) -> Optional[str]:
    """None when `current -> target` is a valid lifecycle step, otherwise the reason it is not."""
    if current not in TRANSITIONS:
        return f"Case status '{current}' is not part of the investigation lifecycle."
    if target == current:
        return f"Case is already {STATUS_LABELS[current]}."
    if target not in TRANSITIONS[current]:
        return f"Cannot move a case from {STATUS_LABELS[current]} to {STATUS_LABELS.get(target, target)}."
    return None


# Naive timestamps in the case data (cases, events, logins, transactions …) are bank-local wall-clock
# time: Indian Standard Time, UTC+05:30 (no daylight saving). The generator places attack logins at
# 01:00–04:00 local and stores login_hour from the same values, so they must not be read as UTC.
CASE_DATA_TZ = timezone(timedelta(hours=5, minutes=30), "IST")


def to_case_data_time(utc_naive: datetime) -> datetime:
    """Convert a naive-UTC instant to the naive IST wall-clock convention of the case tables."""
    return (utc_naive.replace(tzinfo=timezone.utc).astimezone(CASE_DATA_TZ)).replace(tzinfo=None)


def utc_now_naive() -> datetime:
    """Current UTC time without tzinfo (all DateTime columns in this schema are naive)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def as_utc(value: datetime) -> datetime:
    """Mark a stored naive-UTC workflow timestamp as UTC for API output."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def excerpt(text: str, limit: int = NOTE_EXCERPT_LENGTH) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"

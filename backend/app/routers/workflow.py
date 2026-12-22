"""Investigation workflow routes: case status lifecycle, investigator notes and activity history.

All routes require an authenticated investigator; writes additionally require a workflow role
(app.case_workflow.WORKFLOW_ROLES, and CLOSE_ROLES to close). Nothing here performs or simulates
banking actions: only the case's investigation status, notes and audit trail are persisted.
"""
from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import case_workflow as wf
from app.dependencies import CurrentInvestigator, DbSession
from app.models import AuthUser, Case, CaseActivity, CaseNote
from app.schemas import (
    AnalystOut,
    CaseActivityOut,
    CaseActivityResponse,
    CaseNoteCreate,
    CaseNoteOut,
    CaseNotesResponse,
    CaseWorkflowOut,
    ErrorResponse,
    StatusTransitionOption,
    StatusTransitionRequest,
    StatusTransitionResult,
)

logger = logging.getLogger("cybermulex.workflow")

router = APIRouter(prefix="/api/cases", tags=["workflow"])

CaseIdPath = Annotated[
    str,
    Path(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$", description="Case identifier"),
]

_UNAUTHORIZED = {
    "model": ErrorResponse,
    "description": "Authentication required, or the bearer token is invalid or expired.",
}
_NOT_FOUND = {"model": ErrorResponse, "description": "Case not found."}
_FORBIDDEN = {"model": ErrorResponse, "description": "The investigator's role may not perform this action."}
_CONFLICT = {
    "model": ErrorResponse,
    "description": "The case status changed since it was read, or the transition is not allowed from the current status.",
}
_DB = {"model": ErrorResponse, "description": "Database error; the request could not be completed."}


def _get_case(db: Session, case_id: str) -> Case:
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Case '{case_id}' not found.")
    return case


def _analyst(user: AuthUser | None, username: str) -> AnalystOut:
    # The stored username is kept even if the login account is later removed.
    if user is None:
        return AnalystOut(username=username, full_name=username, role="unknown")
    return AnalystOut(username=user.username, full_name=user.full_name, role=user.role)


def _activity_out(a: CaseActivity) -> CaseActivityOut:
    return CaseActivityOut(
        id=a.id,
        case_id=a.case_id,
        activity_type=a.activity_type,
        actor=_analyst(a.actor, a.actor_username),
        from_status=a.from_status,
        to_status=a.to_status,
        detail=a.detail,
        note_id=a.note_id,
        created_at=wf.as_utc(a.created_at),
    )


def _note_out(n: CaseNote) -> CaseNoteOut:
    return CaseNoteOut(
        id=n.id,
        case_id=n.case_id,
        body=n.body,
        author=_analyst(n.author, n.author_username),
        created_at=wf.as_utc(n.created_at),
    )


def _workflow_out(case: Case, user: AuthUser) -> CaseWorkflowOut:
    current = case.status
    known = current in wf.TRANSITIONS
    return CaseWorkflowOut(
        case_id=case.case_id,
        status=current,
        status_label=wf.STATUS_LABELS.get(current, current),
        is_lifecycle_status=known,
        is_terminal=known and not wf.allowed_targets(current),
        updated_at=case.updated_at,
        can_add_notes=wf.can_write(user.role),
        transitions=[
            StatusTransitionOption(
                to_status=target,
                label=wf.STATUS_LABELS[target],
                reason_required=wf.reason_required(current, target),
                permitted=wf.role_permits(user.role, target),
            )
            for target in wf.allowed_targets(current)
        ],
    )


@router.get(
    "/{case_id}/workflow",
    response_model=CaseWorkflowOut,
    responses={401: _UNAUTHORIZED, 404: _NOT_FOUND, 503: _DB},
)
def get_workflow(case_id: CaseIdPath, db: DbSession, user: CurrentInvestigator) -> CaseWorkflowOut:
    """Current investigation status and the transitions available to the requesting investigator."""
    return _workflow_out(_get_case(db, case_id), user)


@router.post(
    "/{case_id}/status",
    response_model=StatusTransitionResult,
    responses={401: _UNAUTHORIZED, 403: _FORBIDDEN, 404: _NOT_FOUND, 409: _CONFLICT, 503: _DB},
)
def change_status(
    case_id: CaseIdPath, body: StatusTransitionRequest, db: DbSession, user: CurrentInvestigator
) -> StatusTransitionResult:
    """Move a case along the investigation lifecycle and record the change in its activity history."""
    case = _get_case(db, case_id)
    current = case.status
    if body.expected_status != current:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Case status changed to {wf.STATUS_LABELS.get(current, current)} since it was loaded. Reload and try again.",
        )
    problem = wf.transition_error(current, body.to_status)
    if problem:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=problem)
    if not wf.role_permits(user.role, body.to_status):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Your role may not move a case to {wf.STATUS_LABELS[body.to_status]}.",
        )
    reason = (body.reason or "").strip()
    if wf.reason_required(current, body.to_status) and not reason:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"A reason is required to move a case to {wf.STATUS_LABELS[body.to_status]}.",
        )

    now = wf.utc_now_naive()
    # Conditional update: if another request changed the status meanwhile, nothing is written.
    result = db.execute(
        update(Case)
        .where(Case.case_id == case_id, Case.status == current)
        # cases.updated_at follows the case tables' IST wall-clock convention; the activity row below
        # stores UTC (returned with an explicit "Z").
        .values(status=body.to_status, updated_at=wf.to_case_data_time(now))
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Case status changed since it was loaded. Reload and try again.",
        )
    activity = CaseActivity(
        case_id=case_id,
        activity_type=wf.ACTIVITY_STATUS_CHANGE,
        actor_id=user.id,
        actor_username=user.username,
        from_status=current,
        to_status=body.to_status,
        detail=reason,
        created_at=now,
    )
    db.add(activity)
    db.commit()
    db.refresh(case)
    db.refresh(activity)
    logger.info("Case %s status %s -> %s by %s.", case_id, current, body.to_status, user.username)
    return StatusTransitionResult(workflow=_workflow_out(case, user), activity=_activity_out(activity))


@router.get(
    "/{case_id}/notes",
    response_model=CaseNotesResponse,
    responses={401: _UNAUTHORIZED, 404: _NOT_FOUND, 503: _DB},
)
def list_notes(case_id: CaseIdPath, db: DbSession, _: CurrentInvestigator) -> CaseNotesResponse:
    """Investigator notes for a case, oldest first."""
    _get_case(db, case_id)
    notes = db.scalars(
        select(CaseNote).where(CaseNote.case_id == case_id).order_by(CaseNote.created_at.asc(), CaseNote.id.asc())
    ).all()
    return CaseNotesResponse(case_id=case_id, notes=[_note_out(n) for n in notes])


@router.post(
    "/{case_id}/notes",
    response_model=CaseNoteOut,
    status_code=status.HTTP_201_CREATED,
    responses={401: _UNAUTHORIZED, 403: _FORBIDDEN, 404: _NOT_FOUND, 503: _DB},
)
def add_note(case_id: CaseIdPath, body: CaseNoteCreate, db: DbSession, user: CurrentInvestigator) -> CaseNoteOut:
    """Add an investigator note; the note is attributed to the authenticated investigator."""
    _get_case(db, case_id)
    if not wf.can_write(user.role):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Your role may not add case notes.")
    text = body.body.strip()
    if not text:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Note cannot be empty.")
    now = wf.utc_now_naive()
    note = CaseNote(case_id=case_id, author_id=user.id, author_username=user.username, body=text, created_at=now)
    db.add(note)
    db.flush()
    db.add(
        CaseActivity(
            case_id=case_id,
            activity_type=wf.ACTIVITY_NOTE_ADDED,
            actor_id=user.id,
            actor_username=user.username,
            detail=wf.excerpt(text),
            note_id=note.id,
            created_at=now,
        )
    )
    db.commit()
    db.refresh(note)
    logger.info("Note %d added to case %s by %s.", note.id, case_id, user.username)
    return _note_out(note)


@router.get(
    "/{case_id}/activity",
    response_model=CaseActivityResponse,
    responses={401: _UNAUTHORIZED, 404: _NOT_FOUND, 503: _DB},
)
def list_activity(case_id: CaseIdPath, db: DbSession, _: CurrentInvestigator) -> CaseActivityResponse:
    """Investigation activity history for a case, in chronological order."""
    _get_case(db, case_id)
    rows = db.scalars(
        select(CaseActivity)
        .where(CaseActivity.case_id == case_id)
        .order_by(CaseActivity.created_at.asc(), CaseActivity.id.asc())
    ).all()
    return CaseActivityResponse(case_id=case_id, activities=[_activity_out(a) for a in rows])

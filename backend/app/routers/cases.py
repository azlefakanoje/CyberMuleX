"""Read-only investigation case routes (all require an authenticated investigator)."""
from __future__ import annotations

from pathlib import Path as FsPath
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy import case as sql_case
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.case_risk import build_case_risk
from app.dependencies import CurrentInvestigator, DbSession, parse_json_column
from app.graph_artifacts import (
    GraphArtifactCorrupt,
    GraphArtifactMissing,
    get_graphs_dir,
    load_case_graph,
)
from app.models import Case, CaseEvent, ResponseAction
from app.schemas import (
    ActionLiteral,
    CaseDetail,
    CaseEventOut,
    CaseGraphResponse,
    CaseListItem,
    CaseListResponse,
    CaseResponsesResponse,
    CaseRiskResponse,
    CaseSortField,
    CaseSortLiteral,
    CaseTimelineResponse,
    ErrorResponse,
    ResponseActionOut,
    SeverityLiteral,
    SortOrder,
)

router = APIRouter(prefix="/api/cases", tags=["cases"])

CaseIdPath = Annotated[
    str,
    Path(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$", description="Case identifier"),
]

_SORTS = {
    "risk_desc": (Case.risk_score.desc(), Case.case_id.asc()),
    "risk_asc": (Case.risk_score.asc(), Case.case_id.asc()),
    "opened_desc": (Case.opened_at.desc(), Case.case_id.asc()),
    "opened_asc": (Case.opened_at.asc(), Case.case_id.asc()),
}

# Severity sorts by rank (LOW < MEDIUM < HIGH < CRITICAL), not alphabetically.
_SEVERITY_RANK = sql_case(
    (Case.severity == "LOW", 1),
    (Case.severity == "MEDIUM", 2),
    (Case.severity == "HIGH", 3),
    (Case.severity == "CRITICAL", 4),
    else_=0,
)
_SORT_FIELDS = {
    "risk_score": Case.risk_score,
    "cyber_score": Case.cyber_score,
    "financial_score": Case.financial_score,
    "network_score": Case.network_score,
    "total_amount": Case.total_amount,
    "opened_at": Case.opened_at,
    "updated_at": Case.updated_at,
    "severity": _SEVERITY_RANK,
    "status": Case.status,
    "case_id": Case.case_id,
    "title": Case.title,
}


def _order_by(sort: Optional[str], sort_by: Optional[str], order: Optional[str]) -> tuple:
    if sort is not None:
        if sort_by is not None or order is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Use either 'sort' (legacy) or 'sort_by'/'order', not both.",
            )
        return _SORTS[sort]
    field = sort_by or "risk_score"
    column = _SORT_FIELDS[field]
    primary = column.asc() if (order or "desc") == "asc" else column.desc()
    # Deterministic tie-break so pagination never repeats or skips rows.
    return (primary,) if field == "case_id" else (primary, Case.case_id.asc())


# OpenAPI documentation of the error responses the investigation endpoints can actually return.
# 422 (HTTPValidationError, invalid case ID) is documented automatically by FastAPI.
_UNAUTHORIZED_DOC = {
    "model": ErrorResponse,
    "description": "Authentication required, or the bearer token is invalid or expired.",
    "headers": {"WWW-Authenticate": {"description": "Bearer", "schema": {"type": "string"}}},
}
_DB_UNAVAILABLE_DOC = {
    "model": ErrorResponse,
    "description": "Database error; the request could not be completed.",
}


def _investigation_responses(not_found: str, server_error: str) -> dict:
    return {
        401: _UNAUTHORIZED_DOC,
        404: {"model": ErrorResponse, "description": not_found},
        500: {"model": ErrorResponse, "description": server_error},
        503: _DB_UNAVAILABLE_DOC,
    }


def _get_case_or_404(db: Session, case_id: str) -> Case:
    case = db.get(Case, case_id)
    if case is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Case '{case_id}' not found.")
    return case


@router.get("", response_model=CaseListResponse)
def list_cases(
    db: DbSession,
    _: CurrentInvestigator,
    severity: Optional[SeverityLiteral] = None,
    recommended_action: Optional[ActionLiteral] = None,
    case_status: Annotated[
        Optional[str], Query(alias="status", max_length=32, pattern=r"^[A-Z_]+$")
    ] = None,
    is_demo_case: Optional[bool] = None,
    min_risk: Annotated[Optional[float], Query(ge=0, le=100)] = None,
    sort_by: Optional[CaseSortField] = None,
    order: Optional[SortOrder] = None,
    sort: Annotated[
        Optional[CaseSortLiteral], Query(description="Legacy Phase 4A sort; prefer sort_by + order.")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> CaseListResponse:
    """List cases with filtering, sorting (sort_by + order, default risk_score desc) and pagination."""
    order_by = _order_by(sort, sort_by, order)
    filters = []
    if severity is not None:
        filters.append(Case.severity == severity)
    if recommended_action is not None:
        filters.append(Case.recommended_action == recommended_action)
    if case_status is not None:
        filters.append(Case.status == case_status)
    if is_demo_case is not None:
        filters.append(Case.is_demo_case.is_(is_demo_case))
    if min_risk is not None:
        filters.append(Case.risk_score >= min_risk)

    total = db.scalar(select(func.count()).select_from(Case).where(*filters)) or 0
    rows = db.scalars(
        select(Case).where(*filters).order_by(*order_by).limit(limit).offset(offset)
    ).all()
    return CaseListResponse(
        total=int(total),
        limit=limit,
        offset=offset,
        items=[CaseListItem.model_validate(r) for r in rows],
    )


@router.get("/{case_id}", response_model=CaseDetail)
def get_case(case_id: CaseIdPath, db: DbSession, _: CurrentInvestigator) -> CaseDetail:
    """Full case detail including parsed SHAP reasons, risk breakdown and attack chain."""
    case = _get_case_or_404(db, case_id)
    base = CaseListItem.model_validate(case).model_dump()
    return CaseDetail(
        **base,
        summary=case.summary,
        shap_reasons=parse_json_column(case.shap_reasons_json, "shap_reasons_json", case_id),
        anomaly_details=parse_json_column(case.anomaly_details_json, "anomaly_details_json", case_id),
        attack_chain=parse_json_column(case.attack_chain_json, "attack_chain_json", case_id),
    )


@router.get(
    "/{case_id}/timeline",
    response_model=CaseTimelineResponse,
    responses=_investigation_responses(
        not_found="Case not found.",
        server_error="Stored timeline, attack-chain or evidence data for the case is corrupt.",
    ),
)
def get_case_timeline(case_id: CaseIdPath, db: DbSession, _: CurrentInvestigator) -> CaseTimelineResponse:
    """Chronological forensic timeline (stored CaseEvent rows) plus the stored attack chain."""
    case = _get_case_or_404(db, case_id)
    events = db.scalars(
        select(CaseEvent)
        .where(CaseEvent.case_id == case_id)
        .order_by(CaseEvent.timestamp.asc(), CaseEvent.seq_order.asc(), CaseEvent.id.asc())
    ).all()
    out = [
        CaseEventOut(
            id=e.id,
            case_id=e.case_id,
            seq_order=e.seq_order,
            stage=e.stage,
            event_type=e.event_type,
            timestamp=e.timestamp,
            title=e.title,
            description=e.description,
            entity_type=e.entity_type,
            entity_id=e.entity_id,
            severity=e.severity,
            metadata=parse_json_column(e.metadata_json, "metadata_json", f"{case_id}#{e.id}"),
        )
        for e in events
    ]
    attack_chain = parse_json_column(case.attack_chain_json, "attack_chain_json", case_id)
    details = parse_json_column(case.anomaly_details_json, "anomaly_details_json", case_id)
    availability = details.get("evidence_availability") if isinstance(details, dict) else None
    return CaseTimelineResponse(
        case_id=case_id,
        event_count=len(out),
        events=out,
        first_event_at=out[0].timestamp if out else None,
        last_event_at=out[-1].timestamp if out else None,
        attack_chain=attack_chain if isinstance(attack_chain, dict) else None,
        evidence_availability=availability if isinstance(availability, dict) else None,
    )


@router.get(
    "/{case_id}/graph",
    response_model=CaseGraphResponse,
    responses=_investigation_responses(
        not_found="Case not found, or no evidence graph has been generated for it.",
        server_error="The saved evidence graph artifact is invalid.",
    ),
)
def get_case_graph(
    case_id: CaseIdPath,
    db: DbSession,
    _: CurrentInvestigator,
    graphs_dir: Annotated[FsPath, Depends(get_graphs_dir)],
) -> CaseGraphResponse:
    """Saved Cytoscape.js evidence graph artifact for a case (read-only; never regenerated here)."""
    _get_case_or_404(db, case_id)
    try:
        payload = load_case_graph(graphs_dir, case_id)
    except GraphArtifactMissing as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Evidence graph for case '{case_id}' has not been generated.",
        ) from exc
    except GraphArtifactCorrupt as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Evidence graph for case '{case_id}' is unavailable: the saved artifact is invalid.",
        ) from exc
    return CaseGraphResponse.model_validate(payload)


@router.get(
    "/{case_id}/risk",
    response_model=CaseRiskResponse,
    responses=_investigation_responses(
        not_found="Case not found.",
        server_error="Stored risk breakdown or ML explanation data for the case is malformed.",
    ),
)
def get_case_risk(case_id: CaseIdPath, db: DbSession, _: CurrentInvestigator) -> CaseRiskResponse:
    """Stored risk breakdown: pillar scores, weighted contributions, factors and explanations."""
    return build_case_risk(_get_case_or_404(db, case_id))


@router.get("/{case_id}/responses", response_model=CaseResponsesResponse)
def get_case_responses(case_id: CaseIdPath, db: DbSession, _: CurrentInvestigator) -> CaseResponsesResponse:
    """Simulated response actions recorded for a case, newest first."""
    _get_case_or_404(db, case_id)
    rows = db.scalars(
        select(ResponseAction)
        .where(ResponseAction.case_id == case_id)
        .order_by(ResponseAction.created_at.desc(), ResponseAction.id.desc())
    ).all()
    return CaseResponsesResponse(
        case_id=case_id,
        responses=[ResponseActionOut.model_validate(r) for r in rows],
    )

"""Read-only dashboard routes, computed directly from database records."""
from __future__ import annotations

from datetime import date
from typing import Annotated, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics import AnalyticsFilter, compute_analytics
from app.dependencies import CurrentInvestigator, DbSession
from app.engine.risk_scoring import classify_risk_tier
from app.models import Account, Case, LoginEvent, Transaction
from app.schemas import (
    ActionLiteral,
    AnalyticsAvailability,
    AnalyticsFiltersOut,
    AnalyticsResponse,
    DashboardSummary,
    ErrorResponse,
    SeverityLiteral,
    RecentCaseItem,
    RecentCasesResponse,
    RiskDistributionResponse,
    RiskOverview,
    RiskTierBucket,
)

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

SEVERITY_ORDER = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
ACTION_ORDER = ("Monitor", "Verify", "Step-up auth", "Hold", "Block+Investigate")
HIGH_PRIORITY_ACTIONS = ("Hold", "Block+Investigate")
MULE_PROBABILITY_THRESHOLD = 0.5  # same threshold used by the Phase 3 graph builder
# No case lifecycle exists yet (all seeded cases are OPEN); anything not closed counts as active.
CLOSED_CASE_STATUSES = ("CLOSED", "RESOLVED")
# One score inside each band of app.engine.risk_scoring.classify_risk_tier, used only to
# enumerate the existing tiers (in ascending order) from that function itself.
_TIER_PROBE_SCORES = (10.0, 30.0, 50.0, 70.0, 90.0)


def _risk_tiers() -> List[Dict[str, str]]:
    tiers = [classify_risk_tier(s) for s in _TIER_PROBE_SCORES]
    if len({t["action"] for t in tiers}) != len(tiers):
        raise RuntimeError("classify_risk_tier tier boundaries no longer match the dashboard probes.")
    return tiers


def _count(db: Session, stmt) -> int:
    return int(db.scalar(stmt) or 0)


@router.get("/summary", response_model=DashboardSummary)
def dashboard_summary(db: DbSession, _: CurrentInvestigator) -> DashboardSummary:
    total_cases, total_exposure, avg_risk, min_risk, max_risk = db.execute(
        select(
            func.count(Case.case_id),
            func.coalesce(func.sum(Case.total_amount), 0.0),
            func.coalesce(func.avg(Case.risk_score), 0.0),
            func.coalesce(func.min(Case.risk_score), 0.0),
            func.coalesce(func.max(Case.risk_score), 0.0),
        )
    ).one()

    by_severity = {s: 0 for s in SEVERITY_ORDER}
    for sev, cnt in db.execute(select(Case.severity, func.count()).group_by(Case.severity)).all():
        by_severity[sev] = int(cnt)

    by_action = {a: 0 for a in ACTION_ORDER}
    for act, cnt in db.execute(
        select(Case.recommended_action, func.count()).group_by(Case.recommended_action)
    ).all():
        by_action[act] = int(cnt)

    high_priority = _count(
        db,
        select(func.count()).select_from(Case).where(Case.recommended_action.in_(HIGH_PRIORITY_ACTIONS)),
    )
    mule_accounts = _count(
        db,
        select(func.count()).select_from(Account).where(Account.mule_probability >= MULE_PROBABILITY_THRESHOLD),
    )
    total_accounts = _count(db, select(func.count()).select_from(Account))
    exposure = round(float(total_exposure), 2)

    return DashboardSummary(
        active_cases=_count(
            db, select(func.count()).select_from(Case).where(Case.status.not_in(CLOSED_CASE_STATUSES))
        ),
        critical_cases=_count(db, select(func.count()).select_from(Case).where(Case.severity == "CRITICAL")),
        total_monitored_accounts=total_accounts,
        identified_mule_accounts=mule_accounts,
        total_suspicious_transactions=_count(
            db, select(func.count()).select_from(Transaction).where(Transaction.case_id.is_not(None))
        ),
        total_amount_involved=exposure,
        risk_overview=RiskOverview(
            average_risk_score=round(float(avg_risk), 2),
            min_risk_score=round(float(min_risk), 2),
            max_risk_score=round(float(max_risk), 2),
            high_priority_cases=high_priority,
            cases_by_severity=by_severity,
            cases_by_recommended_action=by_action,
        ),
        total_cases=int(total_cases),
        open_cases=_count(db, select(func.count()).select_from(Case).where(Case.status == "OPEN")),
        demo_cases=_count(db, select(func.count()).select_from(Case).where(Case.is_demo_case.is_(True))),
        high_priority_cases=high_priority,
        total_exposure_amount=exposure,
        average_risk_score=round(float(avg_risk), 2),
        max_risk_score=round(float(max_risk), 2),
        cases_by_severity=by_severity,
        cases_by_recommended_action=by_action,
        suspect_mule_accounts=mule_accounts,
        anomalous_logins=_count(
            db, select(func.count()).select_from(LoginEvent).where(LoginEvent.is_anomaly_flag.is_(True))
        ),
        total_accounts=total_accounts,
        total_transactions=_count(db, select(func.count()).select_from(Transaction)),
    )


@router.get("/recent-cases", response_model=RecentCasesResponse)
def recent_cases(
    db: DbSession,
    _: CurrentInvestigator,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> RecentCasesResponse:
    """Most recently opened cases first (ties broken by case_id)."""
    total = _count(db, select(func.count()).select_from(Case))
    rows = db.scalars(
        select(Case).order_by(Case.opened_at.desc(), Case.case_id.asc()).limit(limit).offset(offset)
    ).all()
    return RecentCasesResponse(
        total=total,
        limit=limit,
        offset=offset,
        items=[RecentCaseItem.model_validate(r) for r in rows],
    )


@router.get("/risk-distribution", response_model=RiskDistributionResponse)
def risk_distribution(db: DbSession, _: CurrentInvestigator) -> RiskDistributionResponse:
    """Case counts per risk tier, classified from stored risk_score with the Phase 3 tier logic."""
    tiers = _risk_tiers()
    counts = {t["action"]: 0 for t in tiers}
    amounts = {t["action"]: 0.0 for t in tiers}
    mismatches = 0

    rows = db.execute(select(Case.risk_score, Case.recommended_action, Case.total_amount)).all()
    for risk_score, stored_action, amount in rows:
        action = classify_risk_tier(float(risk_score))["action"]
        counts[action] += 1
        amounts[action] += float(amount)
        if stored_action != action:
            mismatches += 1

    total = len(rows)
    return RiskDistributionResponse(
        total_cases=total,
        tiers=[
            RiskTierBucket(
                recommended_action=t["action"],
                severity=t["severity"],
                band=t["band"],
                count=counts[t["action"]],
                percentage=round(100.0 * counts[t["action"]] / total, 2) if total else 0.0,
                total_amount=round(amounts[t["action"]], 2),
            )
            for t in tiers
        ],
        stored_action_mismatches=mismatches,
    )


StatusParam = Annotated[str, Query(pattern=r"^[A-Z_]{1,32}$")]


@router.get(
    "/analytics",
    response_model=AnalyticsResponse,
    responses={401: {"model": ErrorResponse, "description": "Authentication required."}},
)
def analytics(
    db: DbSession,
    _: CurrentInvestigator,
    date_from: Annotated[Optional[date], Query(description="First case-opened day (inclusive).")] = None,
    date_to: Annotated[Optional[date], Query(description="Last case-opened day (inclusive).")] = None,
    severity: Annotated[List[SeverityLiteral], Query(description="Repeat to select several.")] = [],  # noqa: B006
    case_status: Annotated[List[StatusParam], Query(alias="status", description="Repeat to select several.")] = [],  # noqa: B006
    risk_category: Annotated[List[ActionLiteral], Query(description="Recommended-action tier; repeatable.")] = [],  # noqa: B006
) -> AnalyticsResponse:
    """Fraud-intelligence metrics for one filtered slice of cases (every section uses the same slice)."""
    if date_from is not None and date_to is not None and date_from > date_to:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="date_from must not be after date_to.")
    flt = AnalyticsFilter(
        date_from=date_from,
        date_to=date_to,
        severities=tuple(sorted(set(severity))),
        statuses=tuple(sorted(set(case_status))),
        risk_categories=tuple(sorted(set(risk_category))),
    )
    total, first, last = db.execute(select(func.count(Case.case_id), func.min(Case.opened_at), func.max(Case.opened_at))).one()
    result = compute_analytics(db, flt)
    return AnalyticsResponse(
        filters=AnalyticsFiltersOut(
            date_from=flt.date_from,
            date_to=flt.date_to,
            severities=list(flt.severities),
            statuses=list(flt.statuses),
            risk_categories=list(flt.risk_categories),
        ),
        available=AnalyticsAvailability(
            total_cases=int(total),
            first_case_date=first.date() if first else None,
            last_case_date=last.date() if last else None,
        ),
        **result,
    )

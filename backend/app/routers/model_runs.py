"""Read-only ML model run metrics routes (persisted by Phase 2 training)."""
from __future__ import annotations

from typing import Annotated, Optional

from fastapi import APIRouter, HTTPException, Path, Query, status
from sqlalchemy import select

from app import model_intelligence as mi
from app.dependencies import CurrentInvestigator, DbSession, parse_json_column
from app.models import ModelRun
from app.schemas import (
    AccountExplanation,
    ErrorResponse,
    LoginExplanation,
    ModelOverviewResponse,
    ModelRunListResponse,
    ModelRunOut,
    ScoredAccountList,
    ScoredLoginList,
)

router = APIRouter(prefix="/api/models", tags=["models"])


@router.get("/runs", response_model=ModelRunListResponse)
def list_model_runs(
    db: DbSession,
    _: CurrentInvestigator,
    run_type: Annotated[Optional[str], Query(max_length=32, pattern=r"^[a-z_]+$")] = None,
    selected_only: bool = False,
) -> ModelRunListResponse:
    stmt = select(ModelRun)
    if run_type is not None:
        stmt = stmt.where(ModelRun.run_type == run_type)
    if selected_only:
        stmt = stmt.where(ModelRun.is_selected.is_(True))
    rows = db.scalars(stmt.order_by(ModelRun.id.asc())).all()

    items = [
        ModelRunOut(
            id=r.id,
            model_name=r.model_name,
            run_type=r.run_type,
            precision=r.precision,
            recall=r.recall,
            f1=r.f1,
            roc_auc=r.roc_auc,
            pr_auc=r.pr_auc,
            confusion_matrix=parse_json_column(r.confusion_matrix_json, "confusion_matrix_json", str(r.id)),
            feature_importances=parse_json_column(
                r.feature_importances_json, "feature_importances_json", str(r.id)
            ),
            metrics_extra=parse_json_column(r.metrics_extra_json, "metrics_extra_json", str(r.id)),
            trained_at=r.trained_at,
            is_selected=r.is_selected,
            notes=r.notes,
        )
        for r in rows
    ]
    return ModelRunListResponse(total=len(items), items=items)


# ---------------------------------------------------------------- Phase 7: model intelligence (read-only)
_AUTH = {401: {"model": ErrorResponse, "description": "Authentication required."}}
_NOT_FOUND = {404: {"model": ErrorResponse, "description": "Not found."}}
EntityId = Annotated[str, Path(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")]


@router.get("/overview", response_model=ModelOverviewResponse, responses=_AUTH)
def model_overview(db: DbSession, _: CurrentInvestigator) -> ModelOverviewResponse:
    """Models, artifact status, evaluation regimes (synthetic), feature documentation and limitations."""
    return ModelOverviewResponse.model_validate(mi.overview(db))


@router.get("/accounts", response_model=ScoredAccountList, responses=_AUTH)
def scored_accounts(
    db: DbSession,
    _: CurrentInvestigator,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    q: Annotated[Optional[str], Query(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")] = None,
) -> ScoredAccountList:
    """Accounts ranked by ML mule probability (optionally filtered by account ID)."""
    return ScoredAccountList.model_validate(mi.list_scored_accounts(db, limit, q))


@router.get("/accounts/{account_id}/explanation", response_model=AccountExplanation, responses={**_AUTH, **_NOT_FOUND})
def explain_account(account_id: EntityId, db: DbSession, _: CurrentInvestigator) -> AccountExplanation:
    """Stored SHAP explanation of an account's mule probability (a model prediction, not a finding)."""
    result = mi.account_explanation(db, account_id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Account '{account_id}' not found.")
    return AccountExplanation.model_validate(result)


@router.get("/logins", response_model=ScoredLoginList, responses=_AUTH)
def scored_logins(
    db: DbSession,
    _: CurrentInvestigator,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    flagged_only: bool = True,
) -> ScoredLoginList:
    """Logins ranked by Isolation Forest anomaly score."""
    return ScoredLoginList.model_validate(mi.list_scored_logins(db, limit, flagged_only))


@router.get("/logins/{login_id}/explanation", response_model=LoginExplanation, responses={**_AUTH, **_NOT_FOUND})
def explain_login(login_id: EntityId, db: DbSession, _: CurrentInvestigator) -> LoginExplanation:
    """Behavioural factors behind a login's anomaly score, compared with all scored logins."""
    result = mi.login_explanation(db, login_id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Login '{login_id}' not found.")
    return LoginExplanation.model_validate(result)

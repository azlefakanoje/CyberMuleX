"""Read-only ML model run metrics routes (persisted by Phase 2 training)."""
from __future__ import annotations

from typing import Annotated, Optional

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.dependencies import CurrentInvestigator, DbSession, parse_json_column
from app.models import ModelRun
from app.schemas import ModelRunListResponse, ModelRunOut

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

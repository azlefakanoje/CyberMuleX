"""Public health-check route."""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.database import check_db_health
from app.schemas import HealthResponse

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", response_model=HealthResponse)
def health() -> JSONResponse:
    """Report API and database status. Returns 503 when the database is unreachable."""
    db_status = check_db_health()
    connected = bool(db_status["connected"])
    body = HealthResponse(
        status="ok" if connected else "degraded",
        database_connected=connected,
        database_backend=str(db_status["backend"]),
    )
    return JSONResponse(status_code=200 if connected else 503, content=body.model_dump())


@router.get("/health/live")
def liveness() -> dict:
    """Process liveness only (no database call). Use /api/health for readiness, including the database."""
    return {"status": "ok"}

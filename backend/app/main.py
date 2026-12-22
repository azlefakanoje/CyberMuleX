"""CyberMule X FastAPI application (Phase 4A: auth + read-only investigation API).

Run from the backend/ directory:
    .venv/bin/uvicorn app.main:app --reload
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.data.seed_db import ensure_demo_investigator
from app.database import ACTIVE_DB_BACKEND, SessionLocal, create_tables
from app.routers import auth, cases, dashboard, health, model_runs, workflow

logger = logging.getLogger("cybermulex.api")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Idempotent: creates only missing tables, inserts the demo investigator only if absent.
    create_tables()
    with SessionLocal() as db:
        ensure_demo_investigator(db)
    logger.info("CyberMule X API started (database backend: %s).", ACTIVE_DB_BACKEND)
    yield


app = FastAPI(
    title="CyberMule X API",
    version="0.4.0",
    description="Investigator API for cyber-enabled mule network detection (synthetic data).",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(SQLAlchemyError)
async def database_error_handler(request: Request, exc: SQLAlchemyError) -> JSONResponse:
    logger.error("Database error on %s %s: %s", request.method, request.url.path, exc, exc_info=exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "Database error: the request could not be completed. Please retry later."},
    )


app.include_router(health.router)
app.include_router(auth.router)
app.include_router(cases.router)
app.include_router(dashboard.router)
app.include_router(model_runs.router)
app.include_router(workflow.router)

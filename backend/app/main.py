"""CyberMule X FastAPI application.

Local development (from backend/):
    .venv/bin/uvicorn app.main:app --reload

Production (Render; see render.yaml and docs/DEPLOYMENT.md):
    uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips '*' --no-server-header
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator, Awaitable, Callable

from fastapi import Depends, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from sqlalchemy.exc import SQLAlchemyError

from app.config import Settings, config_security_warnings, production_config_errors, settings
from app.data.seed_db import ensure_demo_investigator
from app.database import ACTIVE_DB_BACKEND, SessionLocal, create_tables, engine
from app.migrations import apply_migrations, pending_migrations
from app.logging_config import configure_logging
from app.dependencies import require_permission
from app.permissions import CASES_READ
from app.request_limits import RequestBodyLimitMiddleware
from app.routers import admin, auth, cases, dashboard, health, model_runs, workflow

logger = logging.getLogger("cybermulex.api")

# Health checks must answer over plain HTTP and for any Host header: Render's checker calls the service
# directly, behind its TLS proxy. They reveal only up/down and the database type.
HEALTH_PATHS = frozenset({"/api/health", "/api/health/live"})

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}
# The API only returns JSON: nothing may be framed, scripted or loaded from its responses.
API_CSP = "default-src 'none'; frame-ancestors 'none'"
# Swagger UI (development only) loads its assets from jsDelivr.
DOCS_CSP = (
    "default-src 'self'; script-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
    "style-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; img-src 'self' data: https://fastapi.tiangolo.com; "
    "frame-ancestors 'none'"
)
HSTS = "max-age=31536000; includeSubDomains"
DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")


def hostname_of(host_header: str) -> str:
    """Host header without the port: "api.example.com:443" -> "api.example.com", "[::1]:8000" -> "[::1]"."""
    if host_header.startswith("["):
        return host_header.split("]", 1)[0] + "]"
    return host_header.rsplit(":", 1)[0]


def host_allowed(host: str, allowed: list[str]) -> bool:
    """Exact host match, or a "*.example.com" pattern for subdomains (same rules as Starlette)."""
    host = host.lower()
    for pattern in allowed:
        if pattern == "*" or host == pattern or (pattern.startswith("*.") and host.endswith(pattern[1:])):
            return True
    return False


class ProductionConfigError(RuntimeError):
    """Raised at startup when production configuration is unsafe; lists every problem, never secret values."""


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # Idempotent: creates only missing tables, inserts the demo investigator only if absent.
    for warning in config_security_warnings(settings):
        logger.warning("Insecure configuration: %s", warning)
    create_tables()
    if settings.auto_migrate:
        apply_migrations(engine)
    else:
        pending = [m.version for m in pending_migrations(engine)]
        if pending:
            raise RuntimeError(f"Pending schema migrations {pending}; run `python -m app.migrations` (AUTO_MIGRATE is false).")
    with SessionLocal() as db:
        ensure_demo_investigator(db)
    logger.info(
        "CyberMule X API started (environment: %s, database backend: %s).", settings.environment, ACTIVE_DB_BACKEND
    )
    yield


def create_app(cfg: Settings = settings) -> FastAPI:
    errors = production_config_errors(cfg)
    if errors:
        raise ProductionConfigError("Refusing to start in production:\n- " + "\n- ".join(errors))

    configure_logging(cfg.log_level, cfg.json_logs)

    docs = cfg.docs_enabled
    allowed_hosts = cfg.allowed_host_list or ["localhost"]
    application = FastAPI(
        title="CyberMule X API",
        version="0.4.0",
        description="Investigator API for cyber-enabled mule network detection (synthetic data).",
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )

    # Added first, so it runs inside the host/HTTPS/security-header middleware and CORS: 413 answers get
    # the same headers as every other response.
    application.add_middleware(RequestBodyLimitMiddleware, max_bytes=cfg.max_request_body_bytes)

    @application.middleware("http")
    async def https_and_security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path
        if path not in HEALTH_PATHS:
            # Reject requests for hosts this deployment does not serve (Host-header attacks, cache poisoning).
            if not host_allowed(hostname_of(request.headers.get("host", "")), allowed_hosts):
                return PlainTextResponse("Invalid host header", status_code=400)
        if cfg.https_required and request.url.scheme != "https" and path not in HEALTH_PATHS:
            # Behind Render's proxy the scheme comes from X-Forwarded-Proto (uvicorn --proxy-headers).
            return RedirectResponse(str(request.url.replace(scheme="https")), status_code=308)
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        is_docs = request.url.path.startswith(DOCS_PATHS)
        response.headers.setdefault("Content-Security-Policy", DOCS_CSP if is_docs else API_CSP)
        if request.url.path.startswith("/api/"):
            # Investigation data must not be stored by browsers or shared caches.
            response.headers.setdefault("Cache-Control", "no-store")
        if cfg.https_required:
            response.headers.setdefault("Strict-Transport-Security", HSTS)
        return response

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=False,  # bearer tokens in the Authorization header; no cookies are used
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],  # every method the frontend sends
        allow_headers=["Authorization", "Content-Type"],
        max_age=600,
    )

    @application.exception_handler(SQLAlchemyError)
    async def database_error_handler(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.error("Database error on %s %s: %s", request.method, request.url.path, type(exc).__name__, exc_info=exc)
        return JSONResponse(
            status_code=503,
            content={"detail": "Database error: the request could not be completed. Please retry later."},
        )

    @application.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        # Full details go to the server log only; clients get a generic message.
        logger.error("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
        return JSONResponse(status_code=500, content={"detail": "Internal server error."})

    application.include_router(health.router)
    application.include_router(auth.router)
    application.include_router(admin.router)
    # Every investigation route needs the cases:read permission (all roles have it; unknown roles do
    # not). Workflow writes additionally check workflow:write / cases:close in app.case_workflow.
    can_read_cases = [Depends(require_permission(CASES_READ))]
    application.include_router(cases.router, dependencies=can_read_cases)
    application.include_router(dashboard.router, dependencies=can_read_cases)
    application.include_router(model_runs.router, dependencies=can_read_cases)
    application.include_router(workflow.router, dependencies=can_read_cases)
    return application


app = create_app(settings)

from __future__ import annotations

import logging
from typing import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

logger = logging.getLogger("cybermulex.database")


class Base(DeclarativeBase):
    """Base declarative class for all ORM models."""


def normalize_database_url(url: str) -> str:
    """Accept the URL forms managed providers issue (Render/Heroku use postgres://), with an explicit driver."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg2://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://") :]
    return url


def redact_database_url(url: str) -> str:
    """The URL with any password replaced, safe for logs and error messages."""
    try:
        return make_url(normalize_database_url(url)).render_as_string(hide_password=True)
    except Exception:  # an unparseable URL must still never be echoed
        return "<unparseable database URL>"


def engine_options(url: str) -> dict:
    """create_engine keyword arguments for a URL (exposed for tests and the data-copy script)."""
    if url.startswith("sqlite"):
        return {"connect_args": {"check_same_thread": False}, "future": True}
    connect_args = {"connect_timeout": settings.db_connect_timeout_seconds}
    if settings.db_statement_timeout_ms:
        # Server-side guard against runaway queries (PostgreSQL statement_timeout, in ms).
        connect_args["options"] = f"-c statement_timeout={settings.db_statement_timeout_ms}"
    return {
        "connect_args": connect_args,
        "pool_pre_ping": True,  # drop connections the provider closed while idle
        "pool_size": settings.db_pool_size,
        "max_overflow": settings.db_max_overflow,
        "pool_timeout": settings.db_pool_timeout_seconds,
        "pool_recycle": settings.db_pool_recycle_seconds,
        "hide_parameters": settings.is_production,  # keep row values out of error logs in production
        "future": True,
    }


def _make_engine(url: str) -> Engine:
    url = normalize_database_url(url)
    is_sqlite = url.startswith("sqlite")
    engine = create_engine(url, **engine_options(url))
    if is_sqlite:
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.close()
    return engine


def init_engine() -> tuple[Engine, str]:
    """Create SQLAlchemy engine, falling back to SQLite only if allowed and needed."""
    primary_url = settings.database_url
    try:
        candidate = _make_engine(primary_url)
        with candidate.connect() as conn:
            conn.execute(text("SELECT 1"))
        backend = "sqlite" if primary_url.startswith("sqlite") else "postgresql"
        logger.info("Connected to primary database (%s: %s).", backend, redact_database_url(primary_url))
        return candidate, backend
    except SQLAlchemyError as exc:
        reason = type(getattr(exc, "orig", None) or exc).__name__
        if settings.is_production or not settings.allow_sqlite_fallback or primary_url.startswith("sqlite"):
            # Never echo the URL's password; the driver error class says why without leaking credentials.
            raise RuntimeError(
                f"Failed to connect to database {redact_database_url(primary_url)} ({reason}). "
                "Check that the database is reachable and DATABASE_URL is correct."
            ) from None
        logger.warning(
            "Primary database unavailable (%s, %s). Falling back to SQLite (%s) - development only.",
            redact_database_url(primary_url),
            reason,
            redact_database_url(settings.sqlite_fallback_url),
        )
        fallback = _make_engine(settings.sqlite_fallback_url)
        with fallback.connect() as conn:
            conn.execute(text("SELECT 1"))
        return fallback, "sqlite-fallback"


engine, ACTIVE_DB_BACKEND = init_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def create_tables() -> None:
    """Create all ORM tables if they do not exist."""
    from app import models  # noqa: F401  (ensures models are registered)

    Base.metadata.create_all(bind=engine)


def check_db_health() -> dict[str, str | bool]:
    """Check active database connectivity for the /api/health endpoint."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"connected": True, "backend": ACTIVE_DB_BACKEND}
    except SQLAlchemyError as exc:
        return {"connected": False, "backend": ACTIVE_DB_BACKEND, "error": str(exc)}

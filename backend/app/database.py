from __future__ import annotations

import logging
from typing import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

logger = logging.getLogger("cybermulex.database")


class Base(DeclarativeBase):
    """Base declarative class for all ORM models."""


def _make_engine(url: str) -> Engine:
    is_sqlite = url.startswith("sqlite")
    connect_args = {"check_same_thread": False} if is_sqlite else {"connect_timeout": 5}
    engine = create_engine(
        url,
        connect_args=connect_args,
        pool_pre_ping=not is_sqlite,
        future=True,
    )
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
        logger.info("Connected to primary database (%s).", backend)
        return candidate, backend
    except SQLAlchemyError as exc:
        if not settings.allow_sqlite_fallback or primary_url.startswith("sqlite"):
            raise RuntimeError(
                f"Failed to connect to database '{primary_url}'. "
                f"Check that the database server is running and credentials in .env are valid. "
                f"Details: {exc}"
            ) from exc

        logger.warning(
            "Primary PostgreSQL database unavailable (%s). Falling back to SQLite (%s).",
            exc,
            settings.sqlite_fallback_url,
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

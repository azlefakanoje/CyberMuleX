"""Additive schema migrations, recorded in `schema_migrations`.

Startup calls `create_tables()` (creates *missing tables* only) and then `apply_migrations()`, which adds
the columns that `create_all` cannot add to tables that already exist. Every migration is:
  * additive: it only creates tables/columns, never drops, renames or rewrites existing data;
  * idempotent: each step checks the live schema first, so a fresh database (where `create_all` already
    built the final shape) and an old one end in the same state;
  * recorded once in `schema_migrations`.

Run manually (e.g. before a deploy, or with AUTO_MIGRATE=false):
    python -m app.migrations            # apply pending migrations
    python -m app.migrations --status   # list applied / pending
"""
from __future__ import annotations

import argparse
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, List, Sequence

from sqlalchemy import Column, inspect, text
from sqlalchemy.engine import Connection, Engine

logger = logging.getLogger("cybermulex.migrations")


@dataclass(frozen=True)
class Migration:
    version: str
    description: str
    apply: Callable[[Connection], List[str]]  # returns a list of human-readable changes made


def _add_missing_columns(conn: Connection, table_name: str, column_names: Sequence[str]) -> List[str]:
    """ALTER TABLE ... ADD COLUMN for each model column that the live table lacks."""
    from app.database import Base

    table = Base.metadata.tables[table_name]
    existing = {c["name"] for c in inspect(conn).get_columns(table_name)}
    changes: List[str] = []
    for name in column_names:
        if name in existing:
            continue
        col: Column = table.c[name]
        ddl = f"ALTER TABLE {table_name} ADD COLUMN {name} {col.type.compile(dialect=conn.dialect)}"
        if col.server_default is not None:
            default_sql = col.server_default.arg
            default_sql = default_sql.compile(dialect=conn.dialect) if hasattr(default_sql, "compile") else default_sql
            ddl += f" DEFAULT {default_sql}"
        if not col.nullable:
            if col.server_default is None:
                raise RuntimeError(f"Migration cannot add NOT NULL column {table_name}.{name} without a default.")
            ddl += " NOT NULL"
        conn.execute(text(ddl))
        changes.append(f"added column {table_name}.{name}")
    return changes


def _m0001_auth_security(conn: Connection) -> List[str]:
    return _add_missing_columns(
        conn,
        "auth_users",
        (
            "is_active",
            "must_change_password",
            "token_version",
            "failed_login_count",
            "locked_until",
            "last_login_at",
            "password_changed_at",
            "mfa_enabled",
            "mfa_secret_encrypted",
            "mfa_pending_secret_encrypted",
            "mfa_last_used_step",
        ),
    )
    # New tables (auth_sessions, auth_revoked_tokens, auth_mfa_recovery_codes, auth_events,
    # schema_migrations) are created by create_tables() before migrations run.


MIGRATIONS: List[Migration] = [
    Migration("0001_auth_security", "Account security columns on auth_users (lockout, MFA, token version)", _m0001_auth_security),
]


def _applied_versions(conn: Connection) -> set[str]:
    if "schema_migrations" not in inspect(conn).get_table_names():
        return set()
    return {row[0] for row in conn.execute(text("SELECT version FROM schema_migrations"))}


def pending_migrations(engine: Engine) -> List[Migration]:
    with engine.connect() as conn:
        applied = _applied_versions(conn)
    return [m for m in MIGRATIONS if m.version not in applied]


def apply_migrations(engine: Engine) -> List[str]:
    """Apply every pending migration, each in its own transaction. Returns the versions applied."""
    from app.database import Base
    from app.models import SchemaMigration

    Base.metadata.create_all(bind=engine, tables=[SchemaMigration.__table__])
    applied_now: List[str] = []
    for migration in MIGRATIONS:
        with engine.begin() as conn:
            if migration.version in _applied_versions(conn):
                continue
            changes = migration.apply(conn)
            conn.execute(
                SchemaMigration.__table__.insert().values(
                    version=migration.version, applied_at=datetime.now(timezone.utc).replace(tzinfo=None)
                )
            )
        logger.info("Applied migration %s (%s): %s", migration.version, migration.description, "; ".join(changes) or "schema already current")
        applied_now.append(migration.version)
    return applied_now


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply CyberMule X schema migrations (additive only).")
    parser.add_argument("--status", action="store_true", help="list applied and pending migrations, change nothing")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")

    from app.database import create_tables, engine

    if args.status:
        pending = {m.version for m in pending_migrations(engine)}
        for m in MIGRATIONS:
            print(f"{'pending ' if m.version in pending else 'applied '} {m.version}  {m.description}")
        return
    create_tables()
    applied = apply_migrations(engine)
    print("Applied: " + (", ".join(applied) if applied else "nothing (schema is current)"))


if __name__ == "__main__":
    main()

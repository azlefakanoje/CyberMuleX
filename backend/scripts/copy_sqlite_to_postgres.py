"""Copy the synthetic dataset (with its existing ML scores and investigation cases) from the local
SQLite database into an empty production database, without retraining anything.

    cd backend
    TARGET_DATABASE_URL='postgres://...'  .venv/bin/python -m scripts.copy_sqlite_to_postgres --dry-run
    TARGET_DATABASE_URL='postgres://...'  .venv/bin/python -m scripts.copy_sqlite_to_postgres

Safety:
  * Refuses to run if any table it would fill already contains rows (never overwrites, deletes or resets).
  * Copies everything in ONE transaction: on any error nothing is written.
  * Does not copy login accounts or anything tied to them (auth_* tables: sessions, MFA recovery codes,
    sign-in audit events), notes/activity history, or schema_migrations. Production creates its own accounts.
  * Never prints database passwords.
"""
from __future__ import annotations

import argparse
import os
import sys
from typing import Dict, List

from sqlalchemy import create_engine, func, insert, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app import models  # noqa: F401  (registers every table on Base.metadata)
from app.config import settings
from app.database import Base, engine_options, normalize_database_url, redact_database_url
from app.logging_config import redact

# Accounts, their sessions/MFA/audit trail, local investigation notes and migration bookkeeping are never
# copied: production creates its own accounts and records its own history.
EXCLUDED_TABLES = (
    "auth_users",
    "auth_sessions",
    "auth_revoked_tokens",
    "auth_mfa_recovery_codes",
    "auth_events",
    "schema_migrations",
    "case_notes",
    "case_activities",
)
BATCH = 1000


def tables_to_copy():
    return [t for t in Base.metadata.sorted_tables if t.name not in EXCLUDED_TABLES]


def row_counts(engine: Engine, tables) -> Dict[str, int]:
    with engine.connect() as conn:
        return {t.name: int(conn.scalar(select(func.count()).select_from(t)) or 0) for t in tables}


def copy(source_url: str, target_url: str, dry_run: bool, allow_non_postgres_target: bool = False) -> int:
    source_url, target_url = normalize_database_url(source_url), normalize_database_url(target_url)
    if not source_url.startswith("sqlite"):
        print("Source must be the local SQLite database.", file=sys.stderr)
        return 2
    if not target_url.startswith("postgresql") and not allow_non_postgres_target:
        print("Target must be PostgreSQL (use --allow-non-postgres-target only for local tests).", file=sys.stderr)
        return 2
    if source_url == target_url:
        print("Source and target are the same database.", file=sys.stderr)
        return 2

    print(f"Source: {redact_database_url(source_url)}")
    print(f"Target: {redact_database_url(target_url)}")
    source = create_engine(source_url, **engine_options(source_url))
    target = create_engine(target_url, **engine_options(target_url))
    try:
        return _copy(source, target, dry_run)
    finally:
        # Release every pooled connection (the script may be pointed at a production database).
        source.dispose()
        target.dispose()


def _copy(source: Engine, target: Engine, dry_run: bool) -> int:
    tables = tables_to_copy()

    Base.metadata.create_all(bind=target)  # creates only missing tables; existing tables are untouched
    existing = {name: n for name, n in row_counts(target, tables).items() if n}
    if existing:
        print("Refusing to copy: the target already contains data in " + ", ".join(f"{k} ({v} rows)" for k, v in existing.items()), file=sys.stderr)
        print("Nothing was changed. Use an empty database, or restore from a backup instead.", file=sys.stderr)
        return 3

    src_counts = row_counts(source, tables)
    print("Rows to copy: " + ", ".join(f"{k}={v}" for k, v in src_counts.items()))
    print("Not copied (local accounts and their history): " + ", ".join(EXCLUDED_TABLES))
    if dry_run:
        print("Dry run: nothing was written.")
        return 0

    with source.connect() as src, target.begin() as dst:  # single transaction on the target
        for t in tables:
            rows: List[dict] = []
            for row in src.execute(select(t)).mappings():
                rows.append(dict(row))
                if len(rows) >= BATCH:
                    dst.execute(insert(t), rows)
                    rows = []
            if rows:
                dst.execute(insert(t), rows)
        if dst.dialect.name == "postgresql":
            # Explicit ids were inserted: move each serial sequence past the copied maximum.
            for t in tables:
                pk = list(t.primary_key.columns)
                if len(pk) == 1 and pk[0].autoincrement is not False and pk[0].type.python_type is int:
                    dst.execute(
                        text(f"SELECT setval(pg_get_serial_sequence(:t, :c), COALESCE((SELECT MAX({pk[0].name}) FROM {t.name}), 0) + 1, false)"),
                        {"t": t.name, "c": pk[0].name},
                    )

    copied = row_counts(target, tables)
    mismatched = {k: (src_counts[k], copied[k]) for k in src_counts if src_counts[k] != copied[k]}
    if mismatched:
        print(f"Row counts differ after copy: {mismatched}", file=sys.stderr)
        return 4
    print(f"Copied {sum(copied.values())} rows into {len(tables)} tables; counts verified.")
    return 0


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", default=settings.sqlite_fallback_url, help="SQLite URL (default: the local backend database)")
    parser.add_argument("--target", default=os.environ.get("TARGET_DATABASE_URL"), help="Target URL (default: $TARGET_DATABASE_URL)")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-non-postgres-target", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if not args.target:
        parser.error("set TARGET_DATABASE_URL or pass --target")
    try:
        return copy(args.source, args.target, args.dry_run, args.allow_non_postgres_target)
    except SQLAlchemyError as exc:
        # One redacted line: the driver message names host/database, never the password.
        detail = redact(str(getattr(exc, "orig", None) or exc).strip().splitlines()[0])
        print(f"Database error ({type(exc).__name__}): {detail}. Nothing was written.", file=sys.stderr)
        return 5


if __name__ == "__main__":
    raise SystemExit(main())

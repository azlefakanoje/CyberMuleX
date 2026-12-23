"""Copy the synthetic dataset (with its existing ML scores and investigation cases) from a SQLite
database file into an empty production database, without retraining anything.

    cd backend
    TARGET_DATABASE_URL='postgres://...'  .venv/bin/python -m scripts.copy_sqlite_to_postgres --source sqlite:////abs/copy.db --dry-run
    TARGET_DATABASE_URL='postgres://...'  .venv/bin/python -m scripts.copy_sqlite_to_postgres --source sqlite:////abs/copy.db

Safety:
  * Both ends are explicit. `--source` is required and must be an existing, non-empty, readable SQLite file;
    it is opened read-only, so a mistyped path never creates a file. The target comes from `--target` or
    $TARGET_DATABASE_URL (exactly one, or both identical). Nothing touches the target until both are valid.
  * Run as a script, it never opens the application database configured in .env (see the guard below).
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
from pathlib import Path
from typing import Dict, List
from urllib.parse import quote

if __name__ == "__main__":
    # Importing app.database creates the application engine from DATABASE_URL (or .env). This script never uses
    # it: pin it to an in-memory SQLite database so that an import never opens the local working database.
    os.environ["DATABASE_URL"] = "sqlite://"
    os.environ["SQLITE_FALLBACK_URL"] = "sqlite://"
    os.environ["ALLOW_SQLITE_FALLBACK"] = "false"

from sqlalchemy import create_engine, func, insert, select, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError

from app import models  # noqa: F401  (registers every table on Base.metadata)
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


SQLITE_HEADER = b"SQLite format 3\x00"


class SourceError(ValueError):
    """The --source database is missing, empty, unreadable or not a SQLite file."""


def source_file(source_url: str) -> Path:
    """The source database file, validated before anything is opened. Raises SourceError."""
    try:
        url = make_url(source_url)
    except Exception:
        raise SourceError("--source is not a valid database URL; use sqlite:////absolute/path/to/copy.db.") from None
    if url.get_backend_name() != "sqlite":
        raise SourceError("--source must be a SQLite database file (sqlite:////absolute/path/to/copy.db).")
    name = url.database or ""
    if not name or name == ":memory:" or name.startswith("file:"):
        raise SourceError("--source must name a SQLite database file on disk (sqlite:////absolute/path/to/copy.db).")
    path = Path(name).expanduser()
    if not path.exists():
        raise SourceError(f"Source database not found: {path}. Nothing was changed.")
    if not path.is_file():
        raise SourceError(f"Source is not a regular file: {path}. Nothing was changed.")
    if path.stat().st_size == 0:
        raise SourceError(f"Source database is empty (0 bytes): {path}. Nothing was changed.")
    if not os.access(path, os.R_OK):
        raise SourceError(f"Source database is not readable: {path}. Nothing was changed.")
    try:
        with path.open("rb") as fh:
            header = fh.read(len(SQLITE_HEADER))
    except OSError:
        raise SourceError(f"Source database cannot be read: {path}. Nothing was changed.") from None
    if header != SQLITE_HEADER:
        raise SourceError(f"Source is not a SQLite database: {path}. Nothing was changed.")
    return path.resolve()


def open_source_read_only(path: Path) -> Engine:
    """A SQLite engine on `path` in read-only mode: no writes, and no file is ever created."""
    return create_engine(f"sqlite:///file:{quote(str(path))}?mode=ro&uri=true", connect_args={"check_same_thread": False}, future=True)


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
    try:
        source_path = source_file(source_url)  # validated before the target is touched
    except SourceError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    print(f"Source: {redact_database_url(source_url)} (read-only)")
    print(f"Target: {redact_database_url(target_url)}")
    source = open_source_read_only(source_path)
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


def resolve_target(cli_value: str | None, env_value: str | None) -> str:
    """The one explicit target: --target or $TARGET_DATABASE_URL. Raises ValueError when unset, empty or ambiguous."""
    cli = (cli_value or "").strip()
    env = (env_value or "").strip()
    if cli_value is not None and not cli:
        raise ValueError("--target is empty.")
    if env_value is not None and not env and not cli:
        raise ValueError("TARGET_DATABASE_URL is set but empty.")
    if cli and env and cli != env:
        raise ValueError("--target and TARGET_DATABASE_URL name different databases; use only one.")
    target = cli or env
    if not target:
        raise ValueError("No target: set TARGET_DATABASE_URL or pass --target (the script never guesses one).")
    return target


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--source", required=True, help="SQLite file to copy from, e.g. sqlite:////absolute/path/to/copy.db (required)")
    parser.add_argument("--target", default=None, help="Target PostgreSQL URL (or set $TARGET_DATABASE_URL; not both, unless identical)")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--allow-non-postgres-target", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        target = resolve_target(args.target, os.environ.get("TARGET_DATABASE_URL"))
    except ValueError as exc:
        parser.error(str(exc))  # exits 2 before any database is opened
    try:
        return copy(args.source, target, args.dry_run, args.allow_non_postgres_target)
    except SQLAlchemyError as exc:
        # One redacted line: the driver message names host/database, never the password.
        detail = redact(str(getattr(exc, "orig", None) or exc).strip().splitlines()[0])
        print(f"Database error ({type(exc).__name__}): {detail}. Nothing was written.", file=sys.stderr)
        return 5


if __name__ == "__main__":
    raise SystemExit(main())

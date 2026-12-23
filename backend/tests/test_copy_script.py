"""The SQLite -> PostgreSQL data copy: complete, verified, never overwrites, never copies login accounts.
Exercised against a temporary SQLite target (no PostgreSQL server is available in this environment)."""
from __future__ import annotations

import hashlib

import contextlib

from sqlalchemy import create_engine as _create_engine, func, select

from app.config import settings
from app.database import Base
from app.models import AuthUser, Case
from scripts.copy_sqlite_to_postgres import EXCLUDED_TABLES, copy, main, row_counts, tables_to_copy

SOURCE = settings.sqlite_fallback_url


_engines = []


def create_engine(url):
    """Test helper: engines are tracked and disposed after each test (no leaked connections)."""
    eng = _create_engine(url)
    _engines.append(eng)
    return eng


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _dispose_engines():
    yield
    while _engines:
        with contextlib.suppress(Exception):
            _engines.pop().dispose()


def _target(tmp_path):
    return f"sqlite:///{(tmp_path / 'target.db').as_posix()}"


def _source_hash() -> str:
    eng = create_engine(SOURCE)
    with eng.connect() as conn:
        rows = [repr(conn.execute(select(t).order_by(*t.primary_key.columns)).all()) for t in Base.metadata.sorted_tables]
    return hashlib.sha256("".join(rows).encode()).hexdigest()


def test_full_copy_is_verified_and_excludes_accounts(tmp_path, capsys):
    before = _source_hash()
    assert copy(SOURCE, _target(tmp_path), dry_run=False, allow_non_postgres_target=True) == 0
    src, dst = create_engine(SOURCE), create_engine(_target(tmp_path))
    assert row_counts(src, tables_to_copy()) == row_counts(dst, tables_to_copy())
    with dst.connect() as conn:
        assert conn.scalar(select(func.count()).select_from(AuthUser)) == 0
        assert conn.scalar(select(func.count()).select_from(Case)) == 33
    with src.connect() as a, dst.connect() as b:
        assert a.execute(select(Case).order_by(Case.case_id)).all() == b.execute(select(Case).order_by(Case.case_id)).all()
    assert _source_hash() == before  # the source is only read
    out = capsys.readouterr().out
    assert "counts verified" in out and all(t in out for t in EXCLUDED_TABLES)


def test_refuses_to_write_into_a_non_empty_target(tmp_path, capsys):
    assert copy(SOURCE, _target(tmp_path), dry_run=False, allow_non_postgres_target=True) == 0
    dst = create_engine(_target(tmp_path))
    before = row_counts(dst, tables_to_copy())
    assert copy(SOURCE, _target(tmp_path), dry_run=False, allow_non_postgres_target=True) == 3
    assert row_counts(dst, tables_to_copy()) == before
    assert "Refusing to copy" in capsys.readouterr().err


def test_dry_run_writes_no_rows(tmp_path):
    assert copy(SOURCE, _target(tmp_path), dry_run=True, allow_non_postgres_target=True) == 0
    assert sum(row_counts(create_engine(_target(tmp_path)), tables_to_copy()).values()) == 0


def test_a_failure_mid_copy_leaves_the_target_empty(tmp_path, monkeypatch):
    import scripts.copy_sqlite_to_postgres as script

    tables = tables_to_copy()
    real_insert = script.insert

    def failing_insert(table):
        if table.name == "transactions":
            raise RuntimeError("simulated failure")
        return real_insert(table)

    monkeypatch.setattr(script, "insert", failing_insert)
    try:
        copy(SOURCE, _target(tmp_path), dry_run=False, allow_non_postgres_target=True)
    except RuntimeError:
        pass
    assert sum(row_counts(create_engine(_target(tmp_path)), tables).values()) == 0


def test_refuses_unsafe_arguments(tmp_path, capsys):
    assert copy(SOURCE, _target(tmp_path), dry_run=True) == 2  # non-PostgreSQL target without the test flag
    assert copy("postgresql://u:p@h/db", "postgresql://u:p@h2/db", dry_run=True) == 2
    assert copy(SOURCE, SOURCE, dry_run=True, allow_non_postgres_target=True) == 2
    assert "p@" not in capsys.readouterr().out


def test_connection_failure_is_reported_without_the_password(capsys, monkeypatch):
    monkeypatch.delenv("TARGET_DATABASE_URL", raising=False)
    code = main(["--source", SOURCE, "--target", "postgresql://cmx:VerySecret1@127.0.0.1:1/cmx"])  # --source is required
    captured = capsys.readouterr()
    assert code == 5
    assert "VerySecret1" not in captured.out + captured.err
    assert "Nothing was written" in captured.err and "cmx:***@127.0.0.1:1/cmx" in captured.out

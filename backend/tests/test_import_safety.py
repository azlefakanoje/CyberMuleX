"""Operational scripts never guess a database: the import source must be a real SQLite file opened read-only,
and both the import target and the account tool's database must be set explicitly."""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

import scripts.copy_sqlite_to_postgres as script
from app.config import settings
from scripts.copy_sqlite_to_postgres import SourceError, copy, main, open_source_read_only, resolve_target, source_file

BACKEND = Path(__file__).resolve().parents[1]
SOURCE = settings.sqlite_fallback_url  # the suite's test copy of the dataset (a real SQLite file)


def _sqlite_url(path: Path) -> str:
    return f"sqlite:///{path}"


def _fingerprint(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns


@pytest.fixture
def no_target_engine(monkeypatch):
    """Fail the test if the script tries to open any target database."""
    def _refuse(*args, **kwargs):
        raise AssertionError("a database engine was created before the inputs were validated")
    monkeypatch.setattr(script, "create_engine", _refuse)


# ------------------------------------------------------------------ source validation
def test_missing_source_is_refused_and_no_file_is_created(tmp_path, capsys, no_target_engine):
    missing = tmp_path / "typo.db"
    assert copy(_sqlite_url(missing), _sqlite_url(tmp_path / "t.db"), dry_run=True, allow_non_postgres_target=True) == 2
    assert "not found" in capsys.readouterr().err
    assert not missing.exists() and not (tmp_path / "t.db").exists()


def test_empty_source_is_refused(tmp_path, capsys, no_target_engine):
    empty = tmp_path / "empty.db"
    empty.write_bytes(b"")
    assert copy(_sqlite_url(empty), _sqlite_url(tmp_path / "t.db"), dry_run=True, allow_non_postgres_target=True) == 2
    assert "empty" in capsys.readouterr().err and empty.stat().st_size == 0


@pytest.mark.parametrize("content", [b"not a database at all", b"PK\x03\x04zipfile", b"SQLite format 2\x00......"])
def test_non_sqlite_source_is_refused(tmp_path, capsys, no_target_engine, content):
    bogus = tmp_path / "bogus.db"
    bogus.write_bytes(content)
    assert copy(_sqlite_url(bogus), _sqlite_url(tmp_path / "t.db"), dry_run=True, allow_non_postgres_target=True) == 2
    assert "not a SQLite database" in capsys.readouterr().err and bogus.read_bytes() == content


def test_directory_source_is_refused(tmp_path, no_target_engine):
    with pytest.raises(SourceError, match="not a regular file"):
        source_file(_sqlite_url(tmp_path))


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root can read any file")
def test_unreadable_source_is_refused(tmp_path, no_target_engine):
    locked = tmp_path / "locked.db"
    locked.write_bytes(Path(source_file(SOURCE)).read_bytes()[:4096])
    locked.chmod(0)
    try:
        with pytest.raises(SourceError, match="not readable"):
            source_file(_sqlite_url(locked))
    finally:
        locked.chmod(0o600)


@pytest.mark.parametrize("url", ["sqlite://", "sqlite:///:memory:", "sqlite:///file:x.db?mode=ro&uri=true", "postgresql://u@h/db", "::not a url::"])
def test_non_file_sources_are_refused(url):
    with pytest.raises(SourceError):
        source_file(url)


def test_valid_source_is_accepted_and_resolved():
    path = source_file(SOURCE)
    assert path.is_file() and path.is_absolute()


def test_source_is_opened_read_only(tmp_path):
    engine = open_source_read_only(source_file(SOURCE))
    before = _fingerprint(source_file(SOURCE))
    try:
        with engine.connect() as conn:
            assert conn.scalar(text("select count(*) from cases")) > 0  # reading works
            with pytest.raises(OperationalError, match="readonly"):
                conn.execute(text("create table must_not_exist (x int)"))
    finally:
        engine.dispose()
    assert _fingerprint(source_file(SOURCE)) == before


def test_successful_copy_leaves_the_source_byte_identical(tmp_path, capsys):
    before = _fingerprint(source_file(SOURCE))
    assert copy(SOURCE, _sqlite_url(tmp_path / "target.db"), dry_run=False, allow_non_postgres_target=True) == 0
    out = capsys.readouterr().out
    assert "(read-only)" in out and "counts verified" in out
    assert _fingerprint(source_file(SOURCE)) == before


# ------------------------------------------------------------------ target resolution
@pytest.mark.parametrize(
    "cli,env,message",
    [
        (None, None, "No target"),
        ("", None, "--target is empty"),
        ("   ", None, "--target is empty"),
        (None, "", "TARGET_DATABASE_URL is set but empty"),
        ("postgresql://u@a/db", "postgresql://u@b/db", "name different databases"),
    ],
)
def test_unset_empty_or_ambiguous_targets_are_refused(cli, env, message):
    with pytest.raises(ValueError, match=message):
        resolve_target(cli, env)


@pytest.mark.parametrize("cli,env", [("postgresql://u@a/db", None), (None, "postgresql://u@a/db"), ("postgresql://u@a/db", "postgresql://u@a/db")])
def test_one_explicit_target_is_accepted(cli, env):
    assert resolve_target(cli, env) == "postgresql://u@a/db"


def test_cli_without_a_target_fails_before_connecting(monkeypatch, capsys, no_target_engine):
    monkeypatch.delenv("TARGET_DATABASE_URL", raising=False)
    with pytest.raises(SystemExit) as exc:
        main(["--source", SOURCE, "--dry-run"])
    assert exc.value.code == 2 and "No target" in capsys.readouterr().err


def test_cli_requires_source(monkeypatch, capsys, no_target_engine):
    monkeypatch.setenv("TARGET_DATABASE_URL", "postgresql://u@h/db")
    with pytest.raises(SystemExit) as exc:
        main(["--dry-run"])
    assert exc.value.code == 2 and "--source" in capsys.readouterr().err


def test_import_script_never_opens_the_configured_application_database(tmp_path):
    # Run as a script with DATABASE_URL pointing at a database file that does not exist: if the script opened the
    # application database (as importing app.database would), SQLite would create that file.
    sentinel = tmp_path / "local-working.db"
    env = {**os.environ, "DATABASE_URL": _sqlite_url(sentinel), "SQLITE_FALLBACK_URL": _sqlite_url(sentinel)}
    env.pop("TARGET_DATABASE_URL", None)
    run = subprocess.run([sys.executable, "-m", "scripts.copy_sqlite_to_postgres", "--source", SOURCE, "--dry-run"],
                         cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)
    assert run.returncode == 2 and "No target" in run.stderr
    assert not sentinel.exists()


# ------------------------------------------------------------------ account tool (admin bootstrap)
GUARDED_RUN = (
    "import runpy, sys\n"
    "sys.modules['app'] = None\n"  # any application import would fail loudly: proves the guard runs first
    "sys.argv = ['manage_users', 'list']\n"
    "runpy.run_module('scripts.manage_users', run_name='__main__')\n"
)


@pytest.mark.parametrize(
    "extra_env,message",
    [
        ({}, "set DATABASE_URL in the environment"),
        ({"DATABASE_URL": "   "}, "set DATABASE_URL in the environment"),
        ({"DATABASE_URL": "sqlite:////tmp/a.db", "TARGET_DATABASE_URL": "postgresql://u@h/x"}, "name different databases"),
    ],
)
def test_manage_users_refuses_without_an_explicit_unambiguous_database(extra_env, message):
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "TARGET_DATABASE_URL")} | extra_env
    run = subprocess.run([sys.executable, "-c", GUARDED_RUN], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)
    assert run.returncode != 0 and message in run.stderr
    assert "ImportError" not in run.stderr and "ModuleNotFoundError" not in run.stderr  # refused before any app import


def test_manage_users_never_falls_back_to_sqlite_when_the_target_is_unreachable(tmp_path):
    sentinel = tmp_path / "fallback.db"
    env = {**os.environ, "DATABASE_URL": "postgresql://nobody:x@127.0.0.1:1/none", "ALLOW_SQLITE_FALLBACK": "true",
           "SQLITE_FALLBACK_URL": _sqlite_url(sentinel), "ENVIRONMENT": "development"}
    env.pop("TARGET_DATABASE_URL", None)
    run = subprocess.run([sys.executable, "-m", "scripts.manage_users", "list"], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)
    assert run.returncode != 0
    assert not sentinel.exists()  # with fallback allowed, the app engine would have created and used this file
    assert "x@" not in run.stdout + run.stderr  # the password is never echoed


def test_manage_users_still_works_with_an_explicit_database(tmp_path):
    db = tmp_path / "accounts.db"
    env = {**os.environ, "DATABASE_URL": _sqlite_url(db), "SQLITE_FALLBACK_URL": _sqlite_url(db), "SEED_DEMO_INVESTIGATOR": "false"}
    env.pop("TARGET_DATABASE_URL", None)
    run = subprocess.run([sys.executable, "-m", "scripts.manage_users", "list"], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stderr[-400:]
    assert db.exists()  # the explicitly named database is the one used

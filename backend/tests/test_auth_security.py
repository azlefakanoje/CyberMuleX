"""Authentication security controls: rate limiting, lockout, revocation, TOTP MFA with recovery codes,
user management, role-based permissions, session handling, audit events, migrations.

Every test runs on an isolated in-memory database (get_db is overridden), so the real data is untouched.
"""
from __future__ import annotations

import base64
import ipaddress
import json
import logging
import os
import subprocess
import sys
import uuid
from contextlib import contextmanager
from datetime import timedelta
from pathlib import Path
from typing import Dict, Iterator, Optional

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import auth_service as svc
from app import totp
from app.case_workflow import CLOSE_ROLES, WORKFLOW_ROLES
from app.config import Settings, production_config_errors, settings
from app.data.seed_db import hash_password
from app.database import Base, get_db, normalize_database_url
from app.main import app
from app.migrations import MIGRATIONS, apply_migrations, pending_migrations
from app.models import Account, AuthEvent, AuthSession, AuthUser, Case, CustomerUser, MfaRecoveryCode
from app.permissions import CASES_READ, ROLE_PERMISSIONS, has_permission
from app.rate_limit import SlidingWindowLimiter, sign_in_limiter
from app.secret_box import encrypt_secret
from app.security import create_access_token

PASSWORDS = {
    "lead": "Lead-pass-2026-xyz",
    "analyst": "Analyst-pass-2026-xyz",
    "auditor": "Auditor-pass-2026-xyz",
    "root": "Admin-pass-2026-xyz",
}
ROLES = {"lead": "lead_investigator", "analyst": "investigator", "auditor": "auditor", "root": "admin"}
BACKEND = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ fixtures
# Optional: run the isolated-database tests on PostgreSQL instead of SQLite. Set CMX_TEST_PG_ADMIN_URL to a
# role that may create databases on a disposable server; each test then gets its own new database, dropped
# afterwards. Unset (the default), the tests use SQLite as before.
#
# Safety guard: that role creates and drops databases, so the URL must name a PostgreSQL server on this
# machine (loopback host or a Unix-socket directory), and never with ENVIRONMENT=production. Anything else
# stops the test run at collection with an actionable message (which never includes the URL or password).
LOCAL_PG_HOST_NAMES = frozenset({"localhost", "127.0.0.1", "::1"})
PG_SWITCH_HINT = (
    "Set CMX_TEST_PG_ADMIN_URL to a disposable PostgreSQL server on this machine, for example "
    "postgresql+psycopg2://USER:PASSWORD@127.0.0.1:54316/postgres, or unset it to run these tests on SQLite."
)


class UnsafeTestDatabaseError(RuntimeError):
    """CMX_TEST_PG_ADMIN_URL does not name an approved local, non-production PostgreSQL server."""


def _is_local_pg_host(host: str) -> bool:
    if host.startswith("/"):  # Unix-socket directory: same machine
        return True
    if host.lower() in LOCAL_PG_HOST_NAMES:
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def validated_pg_admin_url(raw: Optional[str], environment: str) -> Optional[URL]:
    """The PostgreSQL admin URL for the optional test switch, or None when unset (SQLite default)."""
    raw = (raw or "").strip()
    if not raw:
        return None
    if environment == "production":
        raise UnsafeTestDatabaseError(f"CMX_TEST_PG_ADMIN_URL is refused while ENVIRONMENT=production. {PG_SWITCH_HINT}")
    try:
        url = make_url(normalize_database_url(raw))
    except Exception:
        raise UnsafeTestDatabaseError(f"CMX_TEST_PG_ADMIN_URL is not a valid database URL. {PG_SWITCH_HINT}") from None
    if url.get_backend_name() != "postgresql":
        raise UnsafeTestDatabaseError(f"CMX_TEST_PG_ADMIN_URL must be a PostgreSQL URL. {PG_SWITCH_HINT}")
    # libpq connects to the `host`/`hostaddr` query parameters (possibly comma-separated lists) in preference
    # to the URL host, so every one of them must be local too.
    hosts = [url.host] if url.host else []
    for key in ("host", "hostaddr"):
        value = url.query.get(key)
        for item in (value if isinstance(value, tuple) else (value,) if value else ()):
            hosts.extend(h.strip() for h in str(item).split(",") if h.strip())
    if not hosts:
        raise UnsafeTestDatabaseError(
            f"CMX_TEST_PG_ADMIN_URL must name its host explicitly (libpq would otherwise use PGHOST). {PG_SWITCH_HINT}"
        )
    remote = sorted({h for h in hosts if not _is_local_pg_host(h)})
    if remote:
        raise UnsafeTestDatabaseError(
            f"CMX_TEST_PG_ADMIN_URL points at non-local host(s) {remote}; the switch creates and drops databases, "
            f"so only a server on this machine is allowed. {PG_SWITCH_HINT}"
        )
    return url


PG_ADMIN_URL = validated_pg_admin_url(os.environ.get("CMX_TEST_PG_ADMIN_URL"), settings.environment)


@contextmanager
def disposable_engine(sqlite_url: str, **sqlite_kwargs):
    """A database engine for one test: `sqlite_url` by default, or a fresh PostgreSQL database."""
    if not PG_ADMIN_URL:
        engine = create_engine(sqlite_url, **sqlite_kwargs)
        try:
            yield engine
        finally:
            engine.dispose()
        return
    admin = create_engine(PG_ADMIN_URL, isolation_level="AUTOCOMMIT")
    name = f"cmx_test_{uuid.uuid4().hex[:16]}"
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    engine = create_engine(admin.url.set(database=name))
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(autouse=True)
def _reset_limiter():
    sign_in_limiter.reset()
    yield
    sign_in_limiter.reset()


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def iso(monkeypatch) -> Iterator[Dict]:
    with disposable_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool) as engine:
        yield from _iso(monkeypatch, engine)


def _iso(monkeypatch, engine) -> Iterator[Dict]:
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _fk(dbapi_connection, _):
            dbapi_connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(bind=engine)
    IsoSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)  # as app.database.SessionLocal
    with IsoSession() as db:
        for username, role in ROLES.items():
            db.add(AuthUser(username=username, full_name=username.title(), role=role, password_hash=hash_password(PASSWORDS[username])))
        db.commit()

    def _get_db() -> Iterator[Session]:
        db = IsoSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _get_db
    # Admins must enrol in MFA by default; most tests use an admin that already has, see enrol().
    monkeypatch.setattr(settings, "mfa_required_roles", "admin")
    yield {"Session": IsoSession, "engine": engine}
    app.dependency_overrides.pop(get_db, None)


def login(client, username, password, ip: Optional[str] = None):
    headers = {"X-Forwarded-For": ip} if ip else {}
    return client.post("/api/auth/login", json={"username": username, "password": password}, headers=headers)


def bearer(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def token_for(client, username) -> str:
    resp = login(client, username, PASSWORDS[username])
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def user(iso, username) -> AuthUser:
    with iso["Session"]() as db:
        return db.scalar(select(AuthUser).where(AuthUser.username == username))


def current_code(secret: str, offset_steps: int = 0) -> str:
    return totp.code_at(secret, totp.current_step() + offset_steps)


def enrol(client, iso, username) -> Dict:
    """Enrol `username` in MFA through the API; returns secret and recovery codes."""
    tok = token_for(client, username)
    setup = client.post("/api/auth/mfa/setup", json={"password": PASSWORDS[username]}, headers=bearer(tok))
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    enable = client.post("/api/auth/mfa/enable", json={"code": current_code(secret)}, headers=bearer(tok))
    assert enable.status_code == 200, enable.text
    return {"secret": secret, "codes": enable.json()["recovery_codes"], "token": tok}


def mfa_login(client, username, secret: str, offset_steps: int = 0):
    challenge = login(client, username, PASSWORDS[username]).json()
    assert challenge["mfa_required"] is True and "access_token" not in challenge
    return client.post(
        "/api/auth/mfa/verify",
        json={"challenge_token": challenge["challenge_token"], "code": current_code(secret, offset_steps)},
    )


def events(iso, event_type=None):
    with iso["Session"]() as db:
        q = select(AuthEvent).order_by(AuthEvent.id)
        if event_type:
            q = q.where(AuthEvent.event_type == event_type)
        return db.scalars(q).all()


# ------------------------------------------------------------------ TOTP (RFC 6238 test vectors)
RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


@pytest.mark.parametrize(
    "unix_time, eight_digit",
    [(59, "94287082"), (1111111109, "07081804"), (1111111111, "14050471"), (1234567890, "89005924"), (2000000000, "69279037")],
)
def test_totp_matches_rfc6238_sha1_vectors(unix_time, eight_digit):
    assert totp.code_at(RFC_SECRET, unix_time // 30) == eight_digit[-6:]


def test_totp_accepts_one_step_of_drift_and_rejects_replay():
    secret = totp.new_secret()
    now = 1_700_000_000.0
    step = totp.current_step(now)
    assert totp.verify(secret, totp.code_at(secret, step - 1), now=now) == step - 1
    assert totp.verify(secret, totp.code_at(secret, step + 1), now=now) == step + 1
    assert totp.verify(secret, totp.code_at(secret, step - 2), now=now) is None
    assert totp.verify(secret, totp.code_at(secret, step), now=now, last_used_step=step) is None  # replay
    assert totp.verify(secret, "12345", now=now) is None and totp.verify(secret, "abcdef", now=now) is None


def test_recovery_codes_are_random_formatted_and_hashed_with_a_key():
    codes = totp.new_recovery_codes()
    assert len(codes) == 10 and len(set(codes)) == 10
    assert all(len(c) == 19 and c.count("-") == 3 for c in codes)
    pepper = b"k" * 32
    assert totp.hash_recovery_code(codes[0].lower().replace("-", " "), pepper) == totp.hash_recovery_code(codes[0], pepper)
    assert totp.hash_recovery_code(codes[0], pepper) != totp.hash_recovery_code(codes[0], b"other-key")


# ------------------------------------------------------------------ rate limiting
def test_sliding_window_limiter_blocks_then_recovers():
    limiter = SlidingWindowLimiter()
    for i in range(3):
        assert limiter.hit("k", 3, 60, now=100.0 + i).allowed
    blocked = limiter.hit("k", 3, 60, now=103.0)
    assert not blocked.allowed and blocked.newly_blocked and 1 <= blocked.retry_after <= 60
    assert limiter.hit("k", 3, 60, now=104.0).newly_blocked is False  # audited once per blocking period
    assert limiter.hit("k", 3, 60, now=161.0).allowed  # oldest attempt left the window


def test_per_ip_limit_returns_429_with_retry_after_even_for_correct_password(client, iso, monkeypatch):
    monkeypatch.setattr(settings, "auth_trusted_proxy_hops", 1)
    monkeypatch.setattr(settings, "auth_rate_limit_ip_attempts", 3)
    for _ in range(3):
        assert login(client, "analyst", "wrong-password-1", ip="203.0.113.7").status_code == 401
    resp = login(client, "analyst", PASSWORDS["analyst"], ip="203.0.113.7")
    assert resp.status_code == 429 and int(resp.headers["retry-after"]) > 0
    assert resp.json()["detail"] == "Too many sign-in attempts. Try again later."
    assert login(client, "analyst", PASSWORDS["analyst"], ip="203.0.113.8").status_code == 200  # other client
    assert len(events(iso, "RATE_LIMITED")) == 1


def test_per_username_failure_limit_treats_unknown_and_real_accounts_alike(client, iso, monkeypatch):
    monkeypatch.setattr(settings, "auth_rate_limit_username_failures", 3)
    monkeypatch.setattr(settings, "auth_lockout_threshold", 100)  # isolate the throttle from the lockout
    monkeypatch.setattr(settings, "auth_trusted_proxy_hops", 1)
    answers = {}
    for name in ("analyst", "nobody-here"):
        for i in range(3):  # spread over IPs: only the username limit applies
            assert login(client, name, "wrong-password-1", ip=f"198.51.100.{i}").status_code == 401
        r = login(client, name, "wrong-password-1", ip="198.51.100.99")
        answers[name] = (r.status_code, r.json())
    assert answers["analyst"] == answers["nobody-here"] == (429, {"detail": "Too many sign-in attempts. Try again later."})


def test_trusted_proxy_hops_ignores_forged_leftmost_forwarded_for(client, iso, monkeypatch):
    monkeypatch.setattr(settings, "auth_trusted_proxy_hops", 1)
    monkeypatch.setattr(settings, "auth_rate_limit_ip_attempts", 2)
    for forged in ("1.1.1.1", "2.2.2.2", "3.3.3.3"):  # attacker rotates the forged first entry
        login(client, "analyst", "wrong-password-1", ip=f"{forged}, 192.0.2.50")
    assert login(client, "analyst", PASSWORDS["analyst"], ip="9.9.9.9, 192.0.2.50").status_code == 429



def test_forged_client_address_is_bounded_before_it_is_stored(iso):
    # Behind uvicorn --forwarded-allow-ips '*', the client host is the raw leftmost X-Forwarded-For entry.
    # PostgreSQL rejects values wider than VARCHAR(64), which would lose the failed attempt (lockout bypass).
    forged = TestClient(app, client=("x" * 500, 0))
    assert login(forged, "analyst", "wrong-password-1").status_code == 401
    ipv6 = TestClient(app, client=("2001:DB8:0:0:0:0:0:1", 0))
    assert login(ipv6, "analyst", "wrong-password-1").status_code == 401
    with iso["Session"]() as db:
        assert db.scalar(select(AuthUser).where(AuthUser.username == "analyst")).failed_login_count == 2
    stored = [e.client_ip for e in events(iso, "LOGIN_FAILURE")]
    assert stored == ["x" * svc.CLIENT_IP_MAX, "2001:db8::1"]  # cut to the column width; IPs normalised

# ------------------------------------------------------------------ lockout
def test_account_locks_after_threshold_and_locked_looks_like_wrong_password(client, iso, monkeypatch):
    monkeypatch.setattr(settings, "auth_lockout_threshold", 3)
    for _ in range(3):
        assert login(client, "analyst", "wrong-password-1").status_code == 401
    assert user(iso, "analyst").locked_until is not None
    locked = login(client, "analyst", PASSWORDS["analyst"])
    unknown = login(client, "ghost-user", PASSWORDS["analyst"])
    wrong = login(client, "lead", "wrong-password-1")
    assert locked.status_code == unknown.status_code == wrong.status_code == 401
    assert locked.json() == unknown.json() == wrong.json() == {"detail": "Incorrect username or password."}
    assert [e.event_type for e in events(iso, "ACCOUNT_LOCKED")] == ["ACCOUNT_LOCKED"]


def test_lock_expires_and_success_resets_the_counter(client, iso, monkeypatch):
    monkeypatch.setattr(settings, "auth_lockout_threshold", 2)
    login(client, "analyst", "wrong-password-1")
    login(client, "analyst", "wrong-password-1")
    with iso["Session"]() as db:
        u = db.scalar(select(AuthUser).where(AuthUser.username == "analyst"))
        u.locked_until = svc.utcnow() - timedelta(seconds=1)
        db.commit()
    assert login(client, "analyst", PASSWORDS["analyst"]).status_code == 200
    u = user(iso, "analyst")
    assert u.locked_until is None and u.failed_login_count == 0 and u.last_login_at is not None


def test_disabled_account_cannot_sign_in_and_its_tokens_stop_working(client, iso):
    tok = token_for(client, "analyst")
    with iso["Session"]() as db:
        db.scalar(select(AuthUser).where(AuthUser.username == "analyst")).is_active = False
        db.commit()
    assert client.get("/api/auth/me", headers=bearer(tok)).status_code == 401
    resp = login(client, "analyst", PASSWORDS["analyst"])
    assert resp.status_code == 401 and resp.json()["detail"] == "Incorrect username or password."


# ------------------------------------------------------------------ sessions & revocation
def test_login_creates_a_server_side_session_bound_to_the_token(client, iso):
    tok = token_for(client, "analyst")
    sessions = client.get("/api/auth/sessions", headers=bearer(tok)).json()["sessions"]
    assert len(sessions) == 1 and sessions[0]["current"] is True
    assert "token" not in json.dumps(sessions).lower()


def test_logout_revokes_only_that_session(client, iso):
    first, second = token_for(client, "analyst"), token_for(client, "analyst")
    assert client.post("/api/auth/logout", headers=bearer(first)).status_code == 204
    resp = client.get("/api/auth/me", headers=bearer(first))
    assert resp.status_code == 401 and resp.json()["detail"] == "Session has been revoked."
    assert client.post("/api/auth/logout", headers=bearer(first)).status_code == 401  # cannot reuse
    assert client.get("/api/auth/me", headers=bearer(second)).status_code == 200


def test_logout_all_revokes_every_session(client, iso):
    tokens = [token_for(client, "analyst") for _ in range(3)]
    assert client.post("/api/auth/logout-all", headers=bearer(tokens[0])).status_code == 204
    assert all(client.get("/api/auth/me", headers=bearer(t)).status_code == 401 for t in tokens)
    assert client.get("/api/auth/me", headers=bearer(token_for(client, "analyst"))).status_code == 200


def test_expired_and_revoked_session_rows_are_rejected(client, iso):
    tok = token_for(client, "analyst")
    with iso["Session"]() as db:
        s = db.scalars(select(AuthSession)).one()
        s.expires_at = svc.utcnow() - timedelta(seconds=1)  # server-side expiry beats the JWT's own exp
        db.commit()
    resp = client.get("/api/auth/me", headers=bearer(tok))
    assert resp.status_code == 401 and resp.json()["detail"] == "Token has expired."


@pytest.mark.parametrize(
    "make_token, detail",
    [
        (lambda u: create_access_token(u.username, u.id, u.role, timedelta(seconds=-5), token_version=u.token_version)[0], "Token has expired."),
        (lambda u: create_access_token(u.username, u.id, u.role, token_version=u.token_version + 1)[0], "Session has been revoked."),
        (lambda u: "not-a-jwt", "Could not validate credentials."),
    ],
    ids=["expired", "stale-version", "invalid"],
)
def test_expired_invalid_and_stale_tokens(client, iso, make_token, detail):
    resp = client.get("/api/auth/me", headers=bearer(make_token(user(iso, "analyst"))))
    assert resp.status_code == 401 and resp.json()["detail"] == detail


def test_token_without_session_row_can_still_be_logged_out(client, iso):
    u = user(iso, "analyst")
    tok = create_access_token(u.username, u.id, u.role)[0]
    assert client.get("/api/auth/me", headers=bearer(tok)).status_code == 200
    assert client.post("/api/auth/logout", headers=bearer(tok)).status_code == 204
    assert client.get("/api/auth/me", headers=bearer(tok)).status_code == 401


def test_users_can_revoke_their_own_sessions_but_not_others(client, iso):
    mine, other = token_for(client, "analyst"), token_for(client, "lead")
    my_id = client.get("/api/auth/sessions", headers=bearer(mine)).json()["sessions"][0]["id"]
    other_id = client.get("/api/auth/sessions", headers=bearer(other)).json()["sessions"][0]["id"]
    assert client.delete(f"/api/auth/sessions/{other_id}", headers=bearer(mine)).status_code == 404
    assert client.get("/api/auth/me", headers=bearer(other)).status_code == 200
    assert client.delete(f"/api/auth/sessions/{my_id}", headers=bearer(mine)).status_code == 204
    assert client.get("/api/auth/me", headers=bearer(mine)).status_code == 401


def test_session_validation_never_writes_on_get_requests(client, iso):
    tok = token_for(client, "lead")
    statements = []

    def capture(conn, cursor, statement, *_):
        if statement.lstrip().split(" ", 1)[0].upper() in {"INSERT", "UPDATE", "DELETE"}:
            statements.append(statement)

    event.listen(iso["engine"], "before_cursor_execute", capture)
    try:
        for path in ("/api/auth/me", "/api/auth/sessions", "/api/auth/mfa"):
            assert client.get(path, headers=bearer(tok)).status_code == 200
    finally:
        event.remove(iso["engine"], "before_cursor_execute", capture)
    assert statements == []


# ------------------------------------------------------------------ password change & policy
def test_password_change_requires_current_password_and_revokes_all_sessions(client, iso):
    tok, other = token_for(client, "analyst"), token_for(client, "analyst")
    bad = client.post("/api/auth/password", json={"current_password": "nope-nope-nope", "new_password": "A-new-strong-pass-1"}, headers=bearer(tok))
    assert bad.status_code == 403
    weak = client.post("/api/auth/password", json={"current_password": PASSWORDS["analyst"], "new_password": "short"}, headers=bearer(tok))
    assert weak.status_code == 422
    has_name = client.post("/api/auth/password", json={"current_password": PASSWORDS["analyst"], "new_password": "my-analyst-password"}, headers=bearer(tok))
    assert has_name.status_code == 422 and "username" in has_name.json()["detail"]
    ok = client.post("/api/auth/password", json={"current_password": PASSWORDS["analyst"], "new_password": "A-new-strong-pass-1"}, headers=bearer(tok))
    assert ok.status_code == 204
    assert client.get("/api/auth/me", headers=bearer(tok)).status_code == 401
    assert client.get("/api/auth/me", headers=bearer(other)).status_code == 401
    assert login(client, "analyst", PASSWORDS["analyst"]).status_code == 401
    assert login(client, "analyst", "A-new-strong-pass-1").status_code == 200


def test_password_policy():
    assert svc.password_policy_error("short", "u") is not None
    assert svc.password_policy_error("x" * 80, "u") is not None  # beyond bcrypt's 72 bytes
    assert svc.password_policy_error("aaaaaaaaaaaaaaa", "u") is not None
    assert svc.password_policy_error(" leading-space-pass", "u") is not None
    assert svc.password_policy_error("Correct-horse-battery", "jdoe") is None


# ------------------------------------------------------------------ MFA
def test_mfa_enrolment_requires_password_and_a_valid_code(client, iso):
    tok = token_for(client, "analyst")
    assert client.post("/api/auth/mfa/setup", json={"password": "wrong-password-1"}, headers=bearer(tok)).status_code == 403
    assert client.post("/api/auth/mfa/enable", json={"code": "123456"}, headers=bearer(tok)).status_code == 409  # no setup yet
    secret = client.post("/api/auth/mfa/setup", json={"password": PASSWORDS["analyst"]}, headers=bearer(tok)).json()["secret"]
    wrong = str((int(current_code(secret)) + 1) % 1_000_000).zfill(6)
    assert client.post("/api/auth/mfa/enable", json={"code": wrong}, headers=bearer(tok)).status_code == 401
    assert user(iso, "analyst").mfa_enabled is False
    enabled = client.post("/api/auth/mfa/enable", json={"code": current_code(secret)}, headers=bearer(tok))
    assert enabled.status_code == 200 and len(enabled.json()["recovery_codes"]) == 10
    status_body = client.get("/api/auth/mfa", headers=bearer(tok)).json()
    assert status_body == {"mfa_enabled": True, "setup_pending": False, "required_for_role": False, "recovery_codes_remaining": 10}


def test_mfa_secret_and_recovery_codes_are_never_stored_in_plain_text(client, iso):
    mfa = enrol(client, iso, "analyst")
    with iso["Session"]() as db:
        dump = json.dumps([[str(v) for v in row] for t in Base.metadata.sorted_tables for row in db.execute(select(t)).all()])
        stored = db.scalar(select(AuthUser).where(AuthUser.username == "analyst")).mfa_secret_encrypted
    assert mfa["secret"] not in dump and stored and stored != mfa["secret"]
    for code in mfa["codes"]:
        assert code not in dump and totp.normalize_recovery_code(code) not in dump


def test_mfa_sign_in_needs_a_second_step_and_the_challenge_is_not_a_session(client, iso):
    mfa = enrol(client, iso, "analyst")
    challenge = login(client, "analyst", PASSWORDS["analyst"]).json()
    assert set(challenge) == {"mfa_required", "challenge_token", "expires_at"}
    assert client.get("/api/auth/me", headers=bearer(challenge["challenge_token"])).status_code == 401
    ok = client.post("/api/auth/mfa/verify", json={"challenge_token": challenge["challenge_token"], "code": current_code(mfa["secret"], 1)})
    assert ok.status_code == 200
    assert client.get("/api/auth/me", headers=bearer(ok.json()["access_token"])).json()["mfa_enabled"] is True
    # Single-use: even a still-valid second factor (an unused recovery code) cannot reuse the challenge.
    reuse = client.post("/api/auth/mfa/verify", json={"challenge_token": challenge["challenge_token"], "recovery_code": mfa["codes"][0]})
    assert reuse.status_code == 401 and reuse.json()["detail"].startswith("Sign-in challenge")


def test_totp_code_cannot_be_replayed(client, iso):
    mfa = enrol(client, iso, "analyst")  # enrolment consumed the current step
    assert mfa_login(client, "analyst", mfa["secret"]).status_code == 401
    assert mfa_login(client, "analyst", mfa["secret"], offset_steps=1).status_code == 200
    assert mfa_login(client, "analyst", mfa["secret"], offset_steps=1).status_code == 401


def test_recovery_code_works_once(client, iso):
    mfa = enrol(client, iso, "analyst")

    def use(code):
        challenge = login(client, "analyst", PASSWORDS["analyst"]).json()["challenge_token"]
        return client.post("/api/auth/mfa/verify", json={"challenge_token": challenge, "recovery_code": code})

    assert use(mfa["codes"][0].lower()).status_code == 200
    assert use(mfa["codes"][0]).status_code == 401
    assert [e.detail for e in events(iso, "MFA_RECOVERY_CODE_USED")] == ["remaining=9"]


def test_wrong_mfa_codes_count_toward_lockout(client, iso, monkeypatch):
    monkeypatch.setattr(settings, "auth_lockout_threshold", 3)
    mfa = enrol(client, iso, "analyst")
    challenge = login(client, "analyst", PASSWORDS["analyst"]).json()["challenge_token"]
    for _ in range(3):
        assert client.post("/api/auth/mfa/verify", json={"challenge_token": challenge, "code": "000000"}).status_code == 401
    good = client.post("/api/auth/mfa/verify", json={"challenge_token": challenge, "code": current_code(mfa["secret"], 1)})
    assert good.status_code == 401 and user(iso, "analyst").locked_until is not None


def test_form_login_cannot_bypass_mfa(client, iso):
    enrol(client, iso, "analyst")
    resp = client.post("/api/auth/token", data={"username": "analyst", "password": PASSWORDS["analyst"]})
    assert resp.status_code == 401 and "access_token" not in resp.json()


def test_disable_and_regenerate_require_password_and_code(client, iso):
    mfa = enrol(client, iso, "analyst")
    tok = mfa_login(client, "analyst", mfa["secret"], 1).json()["access_token"]
    assert client.post("/api/auth/mfa/recovery-codes", json={"password": PASSWORDS["analyst"], "code": "000000"}, headers=bearer(tok)).status_code == 401
    new_codes = client.post("/api/auth/mfa/recovery-codes", json={"password": PASSWORDS["analyst"], "recovery_code": mfa["codes"][1]}, headers=bearer(tok))
    assert new_codes.status_code == 200 and set(new_codes.json()["recovery_codes"]).isdisjoint(mfa["codes"])
    assert client.post("/api/auth/mfa/disable", json={"password": "wrong-password-1", "code": current_code(mfa["secret"], -1)}, headers=bearer(tok)).status_code == 403
    off = client.post("/api/auth/mfa/disable", json={"password": PASSWORDS["analyst"], "recovery_code": new_codes.json()["recovery_codes"][0]}, headers=bearer(tok))
    assert off.status_code == 204
    assert client.get("/api/auth/me", headers=bearer(tok)).status_code == 401  # all sessions signed out
    assert "access_token" in login(client, "analyst", PASSWORDS["analyst"]).json()
    with iso["Session"]() as db:
        assert db.scalars(select(MfaRecoveryCode)).all() == []


def test_role_requiring_mfa_is_restricted_until_enrolled(client, iso):
    tok = token_for(client, "root")
    me = client.get("/api/auth/me", headers=bearer(tok)).json()
    assert me["restriction"] == "mfa_enrollment_required" and me["mfa_enrollment_required"] is True
    for path in ("/api/cases", "/api/admin/users", "/api/dashboard/summary"):
        resp = client.get(path, headers=bearer(tok))
        assert resp.status_code == 403 and "Multi-factor" in resp.json()["detail"]
    mfa = enrol(client, iso, "root")
    assert client.get("/api/admin/users", headers=bearer(mfa["token"])).status_code == 200
    assert client.post("/api/auth/mfa/disable", json={"password": PASSWORDS["root"], "recovery_code": mfa["codes"][0]}, headers=bearer(mfa["token"])).status_code == 403


def test_unreadable_mfa_secret_fails_closed(client, iso, monkeypatch):
    mfa = enrol(client, iso, "analyst")
    monkeypatch.setattr(settings, "mfa_encryption_key", "a-different-key-" + "z" * 32)  # e.g. key rotated
    challenge = login(client, "analyst", PASSWORDS["analyst"]).json()["challenge_token"]
    resp = client.post("/api/auth/mfa/verify", json={"challenge_token": challenge, "code": current_code(mfa["secret"], 1)})
    assert resp.status_code == 503 and "access_token" not in resp.json()


# ------------------------------------------------------------------ PostgreSQL test switch guard
SECRET_IN_URL = "Do-not-echo-9x"


def test_pg_switch_unset_keeps_the_sqlite_default():
    assert validated_pg_admin_url(None, "development") is None
    assert validated_pg_admin_url("   ", "test") is None


@pytest.mark.parametrize(
    "raw",
    [
        f"postgresql+psycopg2://admin:{SECRET_IN_URL}@127.0.0.1:54316/postgres",
        f"postgresql://admin:{SECRET_IN_URL}@localhost/postgres",
        f"postgres://admin:{SECRET_IN_URL}@127.0.0.2:5432/postgres",  # whole 127.0.0.0/8 is loopback
        f"postgresql+psycopg2://admin:{SECRET_IN_URL}@[::1]:54316/postgres",
        f"postgresql+psycopg2://admin:{SECRET_IN_URL}@/postgres?host=/tmp/pg-sock",  # Unix socket on this machine
    ],
)
def test_pg_switch_accepts_only_local_servers(raw):
    url = validated_pg_admin_url(raw, "development")
    assert url is not None and url.get_backend_name() == "postgresql"


@pytest.mark.parametrize(
    "raw,environment,reason",
    [
        (f"postgresql://admin:{SECRET_IN_URL}@dpg-abc123-a.oregon-postgres.render.com/cmx", "development", "non-local"),
        (f"postgresql://admin:{SECRET_IN_URL}@db.example.com:5432/postgres", "development", "non-local"),
        (f"postgresql://admin:{SECRET_IN_URL}@10.0.0.5/postgres", "development", "non-local"),
        (f"postgresql://admin:{SECRET_IN_URL}@0.0.0.0/postgres", "development", "non-local"),
        (f"postgresql://admin:{SECRET_IN_URL}@127.0.0.1/postgres?host=db.example.com", "development", "non-local"),
        (f"postgresql://admin:{SECRET_IN_URL}@127.0.0.1/postgres?hostaddr=192.0.2.10", "development", "non-local"),
        (f"postgresql://admin:{SECRET_IN_URL}@127.0.0.1/postgres?host=localhost,db.example.com", "development", "non-local"),
        (f"postgresql://admin:{SECRET_IN_URL}@/postgres", "development", "explicitly"),  # libpq would use PGHOST
        (f"postgresql://admin:{SECRET_IN_URL}@127.0.0.1/postgres", "production", "ENVIRONMENT=production"),
        ("sqlite:///./cybermulex.db", "development", "PostgreSQL URL"),
        (f"mysql://admin:{SECRET_IN_URL}@127.0.0.1/db", "development", "PostgreSQL URL"),
        ("not a url at all", "development", "not a valid"),
    ],
)
def test_pg_switch_refuses_remote_production_and_non_postgres_targets(raw, environment, reason):
    with pytest.raises(UnsafeTestDatabaseError) as err:
        validated_pg_admin_url(raw, environment)
    message = str(err.value)
    assert reason in message and "CMX_TEST_PG_ADMIN_URL" in message
    assert SECRET_IN_URL not in message and "admin:" not in message  # the URL and password are never echoed


def test_pg_switch_misconfiguration_stops_the_run_at_collection():
    env = {**os.environ, "CMX_TEST_PG_ADMIN_URL": f"postgresql://admin:{SECRET_IN_URL}@db.example.com/postgres"}
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_auth_security.py", "-k", "unset_keeps"],
        capture_output=True, text=True, cwd=BACKEND, env=env, timeout=300,
    )
    assert run.returncode != 0
    output = run.stdout + run.stderr
    assert "UnsafeTestDatabaseError" in output and "non-local host(s) ['db.example.com']" in output
    assert SECRET_IN_URL not in output


# ------------------------------------------------------------------ concurrency (two simultaneous requests)
# Each test gives two sessions their own connection to a file database (the in-memory fixture shares one
# connection). A session event runs the competing request at the exact moment between "checked" and
# "claimed", which is the window two real concurrent requests can hit.
@pytest.fixture()
def race(tmp_path) -> Iterator[Dict]:
    with disposable_engine(f"sqlite:///{tmp_path / 'race.db'}", connect_args={"check_same_thread": False}) as engine:
        yield from _race(engine)


def _race(engine) -> Iterator[Dict]:
    Base.metadata.create_all(bind=engine)
    Maker = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)  # as app.database.SessionLocal
    secret = totp.new_secret()
    with Maker() as db:
        user = AuthUser(
            username="racer", full_name="Racer", role="investigator", password_hash=hash_password(PASSWORDS["analyst"]),
            mfa_enabled=True, mfa_secret_encrypted=encrypt_secret(secret),
        )
        db.add(user)
        db.commit()
        codes = svc.replace_recovery_codes(db, user)
        db.commit()
        uid = user.id
    a, b = Maker(), Maker()
    yield {"a": a, "b": b, "ua": a.get(AuthUser, uid), "ub": b.get(AuthUser, uid), "uid": uid,
           "secret": secret, "codes": codes, "Session": Maker}
    a.close()
    b.close()


def run_first_on_update(session: Session, competitor) -> list:
    """Run `competitor` (the other request, which commits) just before `session` executes its first UPDATE."""
    fired: list = []

    @event.listens_for(session, "do_orm_execute")
    def _hook(state):
        if state.is_update and not fired:
            fired.append(True)
            competitor()

    return fired


def test_concurrent_requests_cannot_replay_one_totp_code(race):
    code = current_code(race["secret"])
    results = []
    fired = run_first_on_update(race["b"], lambda: (results.append(svc.verify_totp_for(race["a"], race["ua"], code)), race["a"].commit()))
    results.append(svc.verify_totp_for(race["b"], race["ub"], code))  # b checked the code before a claimed it
    assert fired and results == [True, False]


def test_concurrent_requests_cannot_reuse_one_recovery_code(race):
    code = race["codes"][0]
    results = []
    fired = run_first_on_update(race["b"], lambda: (results.append(svc.consume_recovery_code(race["a"], race["ua"], code)), race["a"].commit()))
    results.append(svc.consume_recovery_code(race["b"], race["ub"], code))
    race["b"].commit()
    assert fired and results == [True, False]
    with race["Session"]() as db:
        assert svc.remaining_recovery_codes(db, db.get(AuthUser, race["uid"])) == len(race["codes"]) - 1


def test_concurrent_failures_are_all_counted(race):
    # Both requests loaded the user (failed_login_count 0) before either recorded its failure.
    svc.register_failure(race["a"], race["ua"], None, svc.LOGIN_FAILURE)
    race["a"].commit()
    svc.register_failure(race["b"], race["ub"], None, svc.LOGIN_FAILURE)
    race["b"].commit()
    with race["Session"]() as db:
        assert db.get(AuthUser, race["uid"]).failed_login_count == 2


def test_concurrent_failures_still_lock_at_the_threshold(race):
    for _ in range(settings.auth_lockout_threshold - 1):
        svc.register_failure(race["a"], race["ua"], None, svc.LOGIN_FAILURE)
        race["a"].commit()
    svc.register_failure(race["b"], race["ub"], None, svc.LOGIN_FAILURE)  # b's copy still says 0 failures
    race["b"].commit()
    with race["Session"]() as db:
        assert svc.is_locked(db.get(AuthUser, race["uid"]))


def test_mfa_challenge_can_only_be_claimed_once_concurrently(race):
    expires = svc.utcnow() + timedelta(minutes=5)
    results = []

    @event.listens_for(race["b"], "before_flush")
    def _a_claims_first(*_):
        if not results:
            results.append(svc.claim_token_id(race["a"], "challenge-jti", expires))
            race["a"].commit()

    results.append(svc.claim_token_id(race["b"], "challenge-jti", expires))  # b's lookup ran before a's insert
    assert results == [True, False]
    assert svc.claim_token_id(race["a"], "challenge-jti", expires) is False  # and any later use


# ------------------------------------------------------------------ user management & RBAC
def admin_token(client, iso) -> str:
    return enrol(client, iso, "root")["token"]


def test_permissions_preserve_the_investigation_roles():
    assert WORKFLOW_ROLES == frozenset({"investigator", "lead_investigator"})
    assert CLOSE_ROLES == frozenset({"lead_investigator"})
    assert all(has_permission(r, CASES_READ) for r in ROLE_PERMISSIONS)
    assert not has_permission("unknown-role", CASES_READ)


def test_non_admins_cannot_manage_users_or_read_auth_events(client, iso):
    for name in ("lead", "analyst", "auditor"):
        tok = token_for(client, name)
        for method, path, body in (("get", "/api/admin/users", None), ("get", "/api/admin/auth-events", None),
                                   ("post", "/api/admin/users", {"username": "x-user", "full_name": "X", "role": "admin", "temporary_password": "Temp-pass-12345"})):
            resp = getattr(client, method)(path, headers=bearer(tok), **({"json": body} if body else {}))
            assert resp.status_code == 403, (name, path)


def test_unknown_roles_are_denied_by_default(client, iso):
    with iso["Session"]() as db:
        db.add(AuthUser(username="legacy", full_name="Legacy", role="superuser", password_hash=hash_password("Legacy-pass-2026-x")))
        db.commit()
    tok = login(client, "legacy", "Legacy-pass-2026-x").json()["access_token"]
    assert client.get("/api/cases", headers=bearer(tok)).status_code == 403
    assert client.get("/api/auth/me", headers=bearer(tok)).json()["permissions"] == []


def _add_case(iso, case_id="CMX-T01"):
    from datetime import datetime

    ts = datetime(2026, 12, 1, 10, 0)
    with iso["Session"]() as db:
        db.add(CustomerUser(user_id="USR-T", full_name="Test", email="t@example.test", home_city="Pune",
                            home_country="IN", kyc_tier="FULL", account_age_days=100, is_compromised_seed=False))
        db.commit()
        db.add(Account(account_id="ACC-T", user_id="USR-T", account_type="SAVINGS", opened_date=ts, home_city="Pune"))
        db.commit()
        db.add(Case(case_id=case_id, title="t", scenario="s", victim_user_id="USR-T", primary_account_id="ACC-T",
                    status="OPEN", severity="HIGH", cyber_score=70.0, financial_score=60.0, network_score=50.0,
                    risk_score=59.0, recommended_action="Hold", current_action="Hold", total_amount=1000.0,
                    opened_at=ts, updated_at=ts, summary="s", is_demo_case=False))
        db.commit()
    return case_id


def test_admin_reads_cases_but_cannot_change_investigations(client, iso):
    case_id = _add_case(iso)
    tok = admin_token(client, iso)
    assert client.get("/api/auth/me", headers=bearer(tok)).json()["permissions"] == ["audit:read", "cases:read", "users:manage"]
    assert client.get(f"/api/cases/{case_id}/workflow", headers=bearer(tok)).status_code == 200
    note = client.post(f"/api/cases/{case_id}/notes", json={"body": "x"}, headers=bearer(tok))
    assert note.status_code == 403 and "role" in note.json()["detail"].lower()
    move = client.post(f"/api/cases/{case_id}/status", json={"to_status": "UNDER_INVESTIGATION", "expected_status": "OPEN"}, headers=bearer(tok))
    assert move.status_code == 403
    # investigators keep their rights; only the lead may close (unchanged behaviour)
    analyst = token_for(client, "analyst")
    assert client.post(f"/api/cases/{case_id}/notes", json={"body": "finding"}, headers=bearer(analyst)).status_code == 201


def test_created_user_must_change_the_temporary_password(client, iso):
    tok = admin_token(client, iso)
    created = client.post(
        "/api/admin/users",
        json={"username": "new.analyst", "full_name": "New Analyst", "role": "investigator", "temporary_password": "Temporary-pass-42"},
        headers=bearer(tok),
    )
    assert created.status_code == 201 and created.json()["must_change_password"] is True
    assert "Temporary-pass-42" not in created.text
    user_tok = login(client, "new.analyst", "Temporary-pass-42").json()["access_token"]
    me = client.get("/api/auth/me", headers=bearer(user_tok)).json()
    assert me["restriction"] == "password_change_required"
    assert client.get("/api/cases", headers=bearer(user_tok)).status_code == 403
    assert client.post("/api/auth/password", json={"current_password": "Temporary-pass-42", "new_password": "Own-secret-pass-77"}, headers=bearer(user_tok)).status_code == 204
    fresh = login(client, "new.analyst", "Own-secret-pass-77").json()["access_token"]
    assert client.get("/api/auth/me", headers=bearer(fresh)).json()["restriction"] is None
    assert client.get("/api/cases", headers=bearer(fresh)).status_code == 200
    # duplicates, weak passwords and unknown roles are refused
    dup = {"username": "new.analyst", "full_name": "Dup", "role": "investigator", "temporary_password": "Temporary-pass-42"}
    assert client.post("/api/admin/users", json=dup, headers=bearer(tok)).status_code == 409
    assert client.post("/api/admin/users", json={**dup, "username": "weak.user", "temporary_password": "short"}, headers=bearer(tok)).status_code == 422
    assert client.post("/api/admin/users", json={**dup, "username": "odd.role", "role": "root"}, headers=bearer(tok)).status_code == 422
    assert client.post("/api/admin/users", json={**dup, "username": "Bad Name!"}, headers=bearer(tok)).status_code == 422


def test_role_change_and_deactivation_revoke_sessions(client, iso):
    tok = admin_token(client, iso)
    analyst_tok = token_for(client, "analyst")
    analyst_id = user(iso, "analyst").id
    resp = client.patch(f"/api/admin/users/{analyst_id}", json={"role": "auditor"}, headers=bearer(tok))
    assert resp.status_code == 200 and resp.json()["role"] == "auditor"
    assert client.get("/api/auth/me", headers=bearer(analyst_tok)).status_code == 401
    analyst_tok = token_for(client, "analyst")
    assert client.patch(f"/api/admin/users/{analyst_id}", json={"is_active": False}, headers=bearer(tok)).status_code == 200
    assert client.get("/api/auth/me", headers=bearer(analyst_tok)).status_code == 401
    assert login(client, "analyst", PASSWORDS["analyst"]).status_code == 401


def test_last_active_admin_cannot_be_removed(client, iso):
    tok = admin_token(client, iso)
    root_id = user(iso, "root").id
    assert client.patch(f"/api/admin/users/{root_id}", json={"role": "auditor"}, headers=bearer(tok)).status_code == 409
    assert client.patch(f"/api/admin/users/{root_id}", json={"is_active": False}, headers=bearer(tok)).status_code == 409


def test_admin_reset_unlock_reset_mfa_and_revoke(client, iso, monkeypatch):
    monkeypatch.setattr(settings, "auth_lockout_threshold", 2)
    tok = admin_token(client, iso)
    mfa = enrol(client, iso, "analyst")
    analyst_id = user(iso, "analyst").id
    login(client, "analyst", "wrong-password-1")
    login(client, "analyst", "wrong-password-1")
    listed = {u["username"]: u for u in client.get("/api/admin/users", headers=bearer(tok)).json()["users"]}
    assert listed["analyst"]["locked"] is True and listed["analyst"]["mfa_enabled"] is True
    assert "password_hash" not in json.dumps(listed) and "mfa_secret" not in json.dumps(listed)
    assert client.post(f"/api/admin/users/{analyst_id}/unlock", headers=bearer(tok)).json()["locked"] is False
    assert client.post(f"/api/admin/users/{analyst_id}/reset-mfa", headers=bearer(tok)).json()["mfa_enabled"] is False
    assert client.get("/api/auth/me", headers=bearer(mfa["token"])).status_code == 401
    assert "access_token" in login(client, "analyst", PASSWORDS["analyst"]).json()  # password only again
    reset = client.post(f"/api/admin/users/{analyst_id}/reset-password", json={"temporary_password": "Reset-temp-pass-9"}, headers=bearer(tok))
    assert reset.status_code == 200 and reset.json()["must_change_password"] is True
    assert login(client, "analyst", PASSWORDS["analyst"]).status_code == 401
    other = login(client, "analyst", "Reset-temp-pass-9").json()["access_token"]
    assert client.post(f"/api/admin/users/{analyst_id}/revoke-sessions", headers=bearer(tok)).status_code == 200
    assert client.get("/api/auth/me", headers=bearer(other)).status_code == 401


# ------------------------------------------------------------------ audit events & secret hygiene
def test_auth_events_record_the_flow_without_secrets(client, iso, caplog):
    caplog.set_level(logging.DEBUG)
    tok = admin_token(client, iso)
    login(client, "analyst", "wrong-password-1")
    analyst = token_for(client, "analyst")
    client.post("/api/auth/logout", headers=bearer(analyst))
    body = client.get("/api/admin/auth-events", params={"limit": 500}, headers=bearer(tok)).json()
    types = {e["event_type"] for e in body["events"]}
    assert {"LOGIN_SUCCESS", "LOGIN_FAILURE", "LOGOUT", "MFA_SETUP_STARTED", "MFA_ENABLED"} <= types
    assert body["total"] == len(body["events"])
    failure = client.get("/api/admin/auth-events", params={"event_type": "LOGIN_FAILURE"}, headers=bearer(tok)).json()["events"]
    assert failure and all(e["username"] == "analyst" and e["outcome"] == "failure" for e in failure)
    everything = json.dumps(body) + caplog.text
    for secret in [*PASSWORDS.values(), "wrong-password-1", tok, analyst]:
        assert secret not in everything


def test_auth_endpoints_never_log_secrets(client, iso, caplog):
    caplog.set_level(logging.DEBUG)
    mfa = enrol(client, iso, "analyst")
    challenge = login(client, "analyst", PASSWORDS["analyst"]).json()["challenge_token"]
    client.post("/api/auth/mfa/verify", json={"challenge_token": challenge, "recovery_code": mfa["codes"][0]})
    for secret in (PASSWORDS["analyst"], mfa["secret"], challenge, mfa["token"], *mfa["codes"]):
        assert secret not in caplog.text


# ------------------------------------------------------------------ migrations
OLD_AUTH_USERS = """CREATE TABLE auth_users (
    id INTEGER PRIMARY KEY AUTOINCREMENT, username VARCHAR(64) NOT NULL UNIQUE, full_name VARCHAR(120) NOT NULL,
    password_hash VARCHAR(255) NOT NULL, role VARCHAR(32) NOT NULL, created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP)"""


def test_migration_upgrades_an_existing_database_without_touching_data(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text(OLD_AUTH_USERS))
        conn.execute(text("INSERT INTO auth_users (username, full_name, password_hash, role) VALUES ('analyst', 'A', 'hash-x', 'lead_investigator')"))
    Base.metadata.create_all(bind=engine)  # what startup does first: adds only the missing tables
    assert [m.version for m in pending_migrations(engine)] == [m.version for m in MIGRATIONS]
    assert apply_migrations(engine) == ["0001_auth_security"]
    with engine.connect() as conn:
        row = conn.execute(text("SELECT username, password_hash, role, is_active, must_change_password, token_version, mfa_enabled FROM auth_users")).one()
    assert tuple(row) == ("analyst", "hash-x", "lead_investigator", 1, 0, 0, 0)
    assert pending_migrations(engine) == [] and apply_migrations(engine) == []  # idempotent
    engine.dispose()


def test_migration_on_a_fresh_database_only_records_itself(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'new.db'}")
    Base.metadata.create_all(bind=engine)
    assert apply_migrations(engine) == ["0001_auth_security"]
    cols = {c["name"] for c in inspect(engine).get_columns("auth_users")}
    assert {"is_active", "token_version", "mfa_secret_encrypted"} <= cols
    engine.dispose()


# ------------------------------------------------------------------ configuration
def test_production_checks_for_the_new_settings():
    base = {**Settings().model_dump(), "environment": "production", "secret_key": "s" * 64, "mfa_encryption_key": "m" * 64,
            "demo_investigator_password": "a-long-unique-demo-pass", "database_url": "postgresql://u:p@h/db",
            "allow_sqlite_fallback": False, "cors_origins": "https://app.example.com", "allowed_hosts": "api.example.com"}
    assert production_config_errors(Settings.model_construct(**base)) == []
    assert any("MFA_ENCRYPTION_KEY" in e for e in production_config_errors(Settings.model_construct(**{**base, "mfa_encryption_key": "short"})))
    assert any("MFA_ENCRYPTION_KEY" in e for e in production_config_errors(Settings.model_construct(**{**base, "mfa_encryption_key": "s" * 64})))
    assert any("PASSWORD_MIN_LENGTH" in e for e in production_config_errors(Settings.model_construct(**{**base, "password_min_length": 8})))
    typo = production_config_errors(Settings.model_construct(**{**base, "mfa_required_roles": "admins"}))
    assert any("MFA_REQUIRED_ROLES" in e and "admins" in e for e in typo)
    assert production_config_errors(Settings.model_construct(**{**base, "mfa_required_roles": "admin,lead_investigator"})) == []
    # With demo seeding off, the demo password is not needed at all.
    assert production_config_errors(Settings.model_construct(**{**base, "seed_demo_investigator": False, "demo_investigator_password": ""})) == []


# ------------------------------------------------------------------ command-line account management
def test_manage_users_cli_creates_an_account_without_echoing_the_password(tmp_path):
    db_url = f"sqlite:///{tmp_path / 'cli.db'}"
    env = {**os.environ, "DATABASE_URL": db_url, "SQLITE_FALLBACK_URL": db_url, "SEED_DEMO_INVESTIGATOR": "false"}
    created = subprocess.run(
        [sys.executable, "-m", "scripts.manage_users", "create", "--username", "Ops.Admin", "--full-name", "Ops", "--role", "admin", "--password-stdin"],
        input="Cli-admin-pass-2026\n", capture_output=True, text=True, cwd=BACKEND, env=env, timeout=120,
    )
    assert created.returncode == 0, created.stderr
    listed = subprocess.run([sys.executable, "-m", "scripts.manage_users", "list"], capture_output=True, text=True, cwd=BACKEND, env=env, timeout=120)
    assert "ops.admin" in listed.stdout and "admin" in listed.stdout and "must-change-password" in listed.stdout
    weak = subprocess.run(
        [sys.executable, "-m", "scripts.manage_users", "create", "--username", "weak", "--full-name", "W", "--role", "auditor", "--password-stdin"],
        input="short\n", capture_output=True, text=True, cwd=BACKEND, env=env, timeout=120,
    )
    assert weak.returncode != 0
    # Same username and name rules as the admin API (PostgreSQL would reject over-long values mid-command).
    bad = [
        subprocess.run(
            [sys.executable, "-m", "scripts.manage_users", "create", "--username", name, "--full-name", full, "--role", "auditor", "--password-stdin"],
            input="Cli-admin-pass-2026\n", capture_output=True, text=True, cwd=BACKEND, env=env, timeout=120,
        )
        for name, full in (("u" * 65, "Long"), ("has space", "Space"), ("ok.name", "N" * 121))
    ]
    assert all(r.returncode != 0 for r in bad), [r.stderr for r in bad]
    listed = subprocess.run([sys.executable, "-m", "scripts.manage_users", "list"], capture_output=True, text=True, cwd=BACKEND, env=env, timeout=120)
    assert "ok.name" not in listed.stdout and "has space" not in listed.stdout
    for out in (created, listed, weak, *bad):
        assert "Cli-admin-pass-2026" not in out.stdout + out.stderr

"""Production hardening regressions: unauthenticated access to every API operation, request-body size limits,
production-only configuration checks and the deployment blueprint's security settings."""
from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import Settings, config_security_warnings, production_config_errors, settings
from app.database import SessionLocal
from app.main import app, create_app
from app.models import AuthEvent
from app.request_limits import RequestBodyLimitMiddleware

REPO_ROOT = Path(__file__).resolve().parents[2]
PUBLIC_OPERATIONS = {
    ("GET", "/api/health"),
    ("GET", "/api/health/live"),
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/token"),
    ("POST", "/api/auth/mfa/verify"),
}


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(app) as c:  # runs startup (migrations), like the other API test modules
        yield c


# ------------------------------------------------------------------ authentication on every operation
def test_every_api_operation_requires_authentication_except_the_public_ones(client):
    operations = [(m.upper(), path) for path, item in app.openapi()["paths"].items() for m in item]
    assert len(operations) >= 45 and PUBLIC_OPERATIONS <= set(operations)
    unexpected = {}
    for method, path in operations:
        if (method, path) in PUBLIC_OPERATIONS:
            continue
        resp = client.request(method, re.sub(r"\{[^}]+\}", "X1", path), json={})
        if resp.status_code != 401:
            unexpected[(method, path)] = resp.status_code
    assert unexpected == {}, f"operations reachable without a token: {unexpected}"


# ------------------------------------------------------------------ request-body size limit
def _auth_events() -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(AuthEvent))


def test_oversized_body_with_content_length_is_refused_before_it_is_read(client):
    before = _auth_events()
    body = b'{"username":"' + b"a" * (2 * 1024 * 1024) + b'","password":"x"}'
    resp = client.post("/api/auth/login", content=body, headers={"Content-Type": "application/json"})
    assert resp.status_code == 413 and resp.json() == {"detail": "Request body too large."}
    assert resp.headers["x-content-type-options"] == "nosniff" and resp.headers["cache-control"] == "no-store"
    assert _auth_events() == before  # the endpoint never ran: no sign-in attempt was recorded


def test_oversized_chunked_body_is_stopped_while_streaming(client):
    def chunks():
        for _ in range(64):
            yield b"x" * 4096  # 256 KiB in total, no Content-Length header
    resp = client.post("/api/auth/login", content=chunks(), headers={"Content-Type": "application/json"})
    assert resp.status_code == 413 and resp.json() == {"detail": "Request body too large."}


def test_oversized_body_is_refused_on_authenticated_write_endpoints_too(client):
    resp = client.post("/api/cases/CMX-1001/notes", content=b"{" + b" " * (settings.max_request_body_bytes + 1) + b"}",
                       headers={"Content-Type": "application/json"})
    assert resp.status_code == 413


def test_bodies_within_the_limit_are_unaffected(client):
    note = "n" * 4000  # the largest legitimate request: a maximum-length note
    assert len(f'{{"body": "{note}"}}'.encode()) < settings.max_request_body_bytes
    resp = client.post("/api/auth/login", json={"username": "nobody-here", "password": "wrong-password-1"})
    assert resp.status_code == 401  # reached the endpoint as before


def test_body_limit_is_configurable():
    small = create_app(Settings.model_construct(**{**settings.model_dump(), "max_request_body_bytes": 1024}))
    with TestClient(small) as c:
        assert c.post("/api/auth/login", content=b"{" + b" " * 2048 + b"}", headers={"Content-Type": "application/json"}).status_code == 413
        assert c.post("/api/auth/login", json={"username": "nobody-here", "password": "wrong-password-1"}).status_code == 401


def test_invalid_content_length_is_rejected():
    sent = []

    async def downstream(scope, receive, send):  # pragma: no cover - must not be reached
        raise AssertionError("request with an invalid Content-Length reached the application")

    async def send(message):
        sent.append(message)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {"type": "http", "method": "POST", "path": "/api/auth/login", "headers": [(b"content-length", b"abc")]}
    asyncio.run(RequestBodyLimitMiddleware(downstream, max_bytes=1024)(scope, receive, send))
    assert sent[0]["type"] == "http.response.start" and sent[0]["status"] == 400


# ------------------------------------------------------------------ production configuration
def _production(**overrides) -> Settings:
    base = {
        **Settings().model_dump(), "environment": "production", "secret_key": "s" * 64, "mfa_encryption_key": "m" * 64,
        "seed_demo_investigator": False, "database_url": "postgresql://u:p@h/db", "allow_sqlite_fallback": False,
        "cors_origins": "https://app.example.com", "allowed_hosts": "api.example.com",
    }
    return Settings.model_construct(**{**base, **overrides})


def test_production_requires_a_separate_mfa_encryption_key():
    assert production_config_errors(_production()) == []
    errors = production_config_errors(_production(mfa_encryption_key=""))
    assert any("MFA_ENCRYPTION_KEY must be set in production" in e for e in errors)
    assert all("m" * 64 not in e and "s" * 64 not in e for e in production_config_errors(_production(mfa_encryption_key="s" * 64)))


def test_development_does_not_require_an_mfa_encryption_key():
    assert production_config_errors(_production(environment="development", mfa_encryption_key="")) == []


def test_demo_seeding_in_production_is_flagged_at_startup():
    seeding = config_security_warnings(_production(seed_demo_investigator=True, demo_investigator_password="a-long-unique-demo-pass"))
    assert any("SEED_DEMO_INVESTIGATOR is on in production" in w for w in seeding)
    assert not any("SEED_DEMO_INVESTIGATOR" in w for w in config_security_warnings(_production()))
    dev = Settings.model_construct(**{**_production().model_dump(), "environment": "development", "seed_demo_investigator": True,
                                      "demo_investigator_password": "a-long-unique-demo-pass"})
    assert not any("SEED_DEMO_INVESTIGATOR" in w for w in config_security_warnings(dev))


# ------------------------------------------------------------------ deployment blueprint
def test_render_blueprint_keeps_the_database_private_and_generates_both_keys():
    blueprint = (REPO_ROOT / "render.yaml").read_text(encoding="utf-8")
    assert re.search(r"(?m)^\s*ipAllowList:\s*\[\]\s*$", blueprint), "the database must not accept outside connections"
    for key in ("SECRET_KEY", "MFA_ENCRYPTION_KEY"):
        assert re.search(rf"(?m)^\s*- key: {key}\s*\n\s*generateValue: true\s*$", blueprint), f"{key} must be generated by Render"
    assert re.search(r"(?m)^\s*value: production\s*$", blueprint) and 'ALLOW_SQLITE_FALLBACK\n        value: "false"' in blueprint
    assert re.search(r"(?m)^\s*- key: DEMO_INVESTIGATOR_PASSWORD\s*\n\s*sync: false\s*$", blueprint), "never committed"

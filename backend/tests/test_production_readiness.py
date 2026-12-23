"""Production configuration: unsafe settings stop startup, HTTPS/hosts/headers/CORS are enforced,
errors never leak internals, database URLs and logs never expose credentials."""
from __future__ import annotations

import io
import json
import logging

import pytest
from fastapi.testclient import TestClient

from app import database
from app.config import DEV_DEFAULT_DEMO_PASSWORD, DEV_DEFAULT_SECRET_KEY, Settings, production_config_errors
from app.logging_config import JsonFormatter, RedactingFilter, redact
from app.main import ProductionConfigError, create_app

GOOD = {
    "environment": "production",
    "secret_key": "s" * 64,
    "mfa_encryption_key": "m" * 64,  # required in production; pinned so the local .env does not matter
    "demo_investigator_password": "a-long-unique-demo-pass",
    # Pinned so the demo-password checks below apply whatever the local .env says about seeding.
    "seed_demo_investigator": True,
    "database_url": "postgresql://cmx:db-password@db.internal:5432/cybermulex",
    "allow_sqlite_fallback": False,
    "cors_origins": "https://cybermulex.vercel.app",
    "allowed_hosts": "api.example.com",
}


def prod(**overrides) -> Settings:
    return Settings.model_construct(**{**Settings().model_dump(), **GOOD, **overrides})


# ------------------------------------------------------------------ startup validation
def test_valid_production_configuration_passes():
    assert production_config_errors(prod()) == []


def test_development_is_never_blocked():
    assert production_config_errors(prod(environment="development", secret_key=DEV_DEFAULT_SECRET_KEY)) == []


def test_unsafe_production_configuration_lists_every_problem_without_values():
    cfg = prod(
        secret_key=DEV_DEFAULT_SECRET_KEY,
        demo_investigator_password=DEV_DEFAULT_DEMO_PASSWORD,
        database_url="sqlite:///./cybermulex.db",
        allow_sqlite_fallback=True,
        cors_origins="http://localhost:5173,*",
        allowed_hosts="*",
        force_https=False,
    )
    errors = production_config_errors(cfg)
    joined = " ".join(errors)
    for name in ("SECRET_KEY", "DEMO_INVESTIGATOR_PASSWORD", "DATABASE_URL", "ALLOW_SQLITE_FALLBACK", "CORS_ORIGINS", "ALLOWED_HOSTS", "FORCE_HTTPS"):
        assert name in joined
    assert DEV_DEFAULT_SECRET_KEY not in joined and DEV_DEFAULT_DEMO_PASSWORD not in joined
    with pytest.raises(ProductionConfigError) as exc:
        create_app(cfg)
    assert DEV_DEFAULT_SECRET_KEY not in str(exc.value)


@pytest.mark.parametrize(
    "field,value",
    [
        ("secret_key", "too-short"),
        ("demo_investigator_password", "short"),
        ("database_url", "mysql://u:p@h/db"),
        ("cors_origins", ""),
        ("cors_origins", "https://app.example.com/path"),
        ("cors_origins", "http://app.example.com"),
        ("allowed_hosts", "localhost"),
        ("allowed_hosts", ""),
    ],
)
def test_each_unsafe_value_is_rejected(field, value):
    assert production_config_errors(prod(**{field: value}))


def test_render_style_postgres_url_is_accepted():
    assert production_config_errors(prod(database_url="postgres://cmx:pw@dpg-x.oregon-postgres.render.com/cmx")) == []


# ------------------------------------------------------------------ HTTP behaviour in production
@pytest.fixture
def prod_client():
    application = create_app(prod())

    @application.get("/api/_boom")
    def boom():  # a deliberately failing route
        raise ValueError("secret internal detail: /srv/app/config.py line 42")

    # No context manager: the lifespan (DB setup) is not needed for these HTTP-level checks.
    return TestClient(application, base_url="https://api.example.com", raise_server_exceptions=False)


def test_http_is_redirected_to_https_except_health_checks(prod_client):
    r = prod_client.get("http://api.example.com/api/cases?limit=5", follow_redirects=False)
    assert r.status_code == 308
    assert r.headers["location"] == "https://api.example.com/api/cases?limit=5"
    assert prod_client.get("http://api.example.com/api/health/live").status_code == 200


def test_https_responses_carry_security_headers(prod_client):
    r = prod_client.get("/api/health/live")
    assert r.status_code == 200
    h = r.headers
    assert h["strict-transport-security"].startswith("max-age=31536000")
    assert h["x-content-type-options"] == "nosniff"
    assert h["x-frame-options"] == "DENY"
    assert h["referrer-policy"] == "no-referrer"
    assert h["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
    assert h["cache-control"] == "no-store"


def test_unknown_hosts_are_rejected_but_health_checks_answer_any_host(prod_client):
    assert prod_client.get("/api/cases", headers={"host": "evil.example.net"}).status_code == 400
    # Render's internal health checker may use an internal Host; health must still answer.
    assert prod_client.get("http://10.0.0.7:10000/api/health/live").status_code == 200


def test_render_external_hostname_is_trusted_automatically(monkeypatch):
    monkeypatch.setenv("RENDER_EXTERNAL_HOSTNAME", "cybermulex-api.onrender.com")
    cfg = prod(allowed_hosts="")
    assert cfg.allowed_host_list == ["cybermulex-api.onrender.com"]
    assert production_config_errors(cfg) == []
    client = TestClient(create_app(cfg), base_url="https://cybermulex-api.onrender.com")
    assert client.get("/api/health/live").status_code == 200
    assert client.get("/api/health/live", headers={"host": "other.onrender.com"}).status_code == 200  # health exempt
    assert client.get("/api/cases", headers={"host": "other.onrender.com"}).status_code == 400


def test_render_environment_starts_with_only_the_documented_variables(monkeypatch):
    """Mirror of render.yaml: ALLOWED_HOSTS left unset, Render provides RENDER_EXTERNAL_HOSTNAME."""
    monkeypatch.setenv("RENDER_EXTERNAL_HOSTNAME", "cybermulex-api.onrender.com")
    env = {
        "ENVIRONMENT": "production",
        "DATABASE_URL": "postgres://cybermulex:pw@dpg-abc-a/cybermulex",
        "ALLOW_SQLITE_FALLBACK": "false",
        "SECRET_KEY": "k" * 43,
        "MFA_ENCRYPTION_KEY": "e" * 43,  # render.yaml: generateValue
        "DEMO_INVESTIGATOR_PASSWORD": "a-long-unique-demo-pass",
        "CORS_ORIGINS": "https://cybermulex.vercel.app",
    }
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("ALLOWED_HOSTS", raising=False)
    cfg = Settings(_env_file=None)
    assert cfg.allowed_host_list == ["cybermulex-api.onrender.com"]
    assert production_config_errors(cfg) == []


def test_local_hosts_are_never_defaults_in_production(monkeypatch):
    monkeypatch.delenv("RENDER_EXTERNAL_HOSTNAME", raising=False)
    assert Settings.model_construct(**{**Settings().model_dump(), "allowed_hosts": ""}).allowed_host_list == ["localhost", "127.0.0.1", "testserver"]
    assert prod(allowed_hosts="").allowed_host_list == []
    assert any("ALLOWED_HOSTS" in e for e in production_config_errors(prod(allowed_hosts="")))


def test_host_patterns():
    from app.main import host_allowed, hostname_of

    assert hostname_of("api.example.com:443") == "api.example.com" and hostname_of("[::1]:8000") == "[::1]"
    assert hostname_of("api.example.com") == "api.example.com"

    assert host_allowed("api.example.com", ["api.example.com"])
    assert host_allowed("a.example.com", ["*.example.com"]) and not host_allowed("example.com.evil.net", ["*.example.com"])
    assert not host_allowed("evil.example.net", ["api.example.com"])


def test_api_docs_are_disabled_in_production(prod_client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert prod_client.get(path).status_code == 404


def test_cors_allows_only_the_configured_origin_without_credentials(prod_client):
    ok = prod_client.options(
        "/api/cases",
        headers={"Origin": "https://cybermulex.vercel.app", "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "authorization"},
    )
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == "https://cybermulex.vercel.app"
    assert "access-control-allow-credentials" not in ok.headers
    bad = prod_client.options(
        "/api/cases",
        headers={"Origin": "https://attacker.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in bad.headers



@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/api/auth/login"),
        ("PATCH", "/api/admin/users/1"),  # Administration: role / enable-disable changes
        ("DELETE", "/api/auth/sessions/abc"),  # Account security: end one session
    ],
)
def test_cors_preflight_allows_every_method_the_frontend_sends(prod_client, method, path):
    # In production the frontend (Vercel) calls the API (Render) cross-origin, so each method needs a preflight.
    r = prod_client.options(
        path,
        headers={"Origin": "https://cybermulex.vercel.app", "Access-Control-Request-Method": method,
                 "Access-Control-Request-Headers": "authorization,content-type"},
    )
    assert r.status_code == 200, r.text
    assert method in r.headers["access-control-allow-methods"]
    assert r.headers["access-control-allow-origin"] == "https://cybermulex.vercel.app"
    assert "access-control-allow-credentials" not in r.headers


def test_cors_preflight_still_refuses_methods_the_api_does_not_use(prod_client):
    r = prod_client.options(
        "/api/cases", headers={"Origin": "https://cybermulex.vercel.app", "Access-Control-Request-Method": "PUT"}
    )
    assert r.status_code == 400

def test_unhandled_errors_return_a_generic_json_500(prod_client):
    r = prod_client.get("/api/_boom")
    assert r.status_code == 500
    assert r.json() == {"detail": "Internal server error."}
    assert "secret internal detail" not in r.text and "Traceback" not in r.text


def test_development_keeps_docs_and_plain_http():
    client = TestClient(create_app(Settings()))
    assert client.get("/openapi.json").status_code == 200
    r = client.get("/api/health/live", follow_redirects=False)
    assert r.status_code == 200 and "strict-transport-security" not in r.headers


# ------------------------------------------------------------------ database configuration
def test_database_urls_are_normalised_for_managed_postgres():
    assert database.normalize_database_url("postgres://u:p@h:5432/db") == "postgresql+psycopg2://u:p@h:5432/db"
    assert database.normalize_database_url("postgresql://u:p@h/db") == "postgresql+psycopg2://u:p@h/db"
    assert database.normalize_database_url("sqlite:///x.db") == "sqlite:///x.db"


def test_database_urls_are_redacted():
    redacted = database.redact_database_url("postgres://cmx:Sup3r-Secret@dpg-1.render.com:5432/cmx")
    assert "Sup3r-Secret" not in redacted and "***" in redacted and "dpg-1.render.com" in redacted
    assert database.redact_database_url("::not a url::") == "<unparseable database URL>"


def test_postgres_engine_has_bounded_pool_and_timeouts(monkeypatch):
    monkeypatch.setattr(database.settings, "environment", "production")
    opts = database.engine_options("postgresql+psycopg2://u:p@h/db")
    assert opts["pool_pre_ping"] is True and opts["hide_parameters"] is True
    assert opts["pool_size"] == 5 and opts["max_overflow"] == 5 and opts["pool_recycle"] == 1800
    assert opts["connect_args"]["connect_timeout"] == 5
    assert opts["connect_args"]["options"] == "-c statement_timeout=15000"
    assert database.engine_options("sqlite:///x.db") == {"connect_args": {"check_same_thread": False}, "future": True}


def test_startup_connection_failure_never_reveals_the_password(monkeypatch):
    monkeypatch.setattr(database.settings, "database_url", "postgresql://cmx:TopSecretPw@127.0.0.1:1/cmx")
    monkeypatch.setattr(database.settings, "allow_sqlite_fallback", False)
    monkeypatch.setattr(database.settings, "db_connect_timeout_seconds", 2)
    with pytest.raises(RuntimeError) as exc:
        database.init_engine()
    message = str(exc.value)
    assert "TopSecretPw" not in message and "***" in message and "OperationalError" in message
    assert exc.value.__cause__ is None  # the driver exception (which may quote the DSN) is not chained


def test_production_never_falls_back_to_sqlite(monkeypatch):
    monkeypatch.setattr(database.settings, "environment", "production")
    monkeypatch.setattr(database.settings, "database_url", "postgresql://cmx:pw@127.0.0.1:1/cmx")
    monkeypatch.setattr(database.settings, "allow_sqlite_fallback", True)
    monkeypatch.setattr(database.settings, "db_connect_timeout_seconds", 2)
    with pytest.raises(RuntimeError):
        database.init_engine()


# ------------------------------------------------------------------ logging
def test_redaction_patterns():
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJhbmFseXN0In0.c2lnbmF0dXJlLXNpZw"
    text = f"Authorization: Bearer {jwt} url=postgresql://cmx:hunter2@db/x password=hunter2 {{\"password\": \"x9\"}}"
    out = redact(text)
    assert jwt not in out and "hunter2" not in out and "x9" not in out
    assert "Bearer [REDACTED]" in out and "postgresql://cmx:***@db/x" in out


def test_json_logs_are_structured_and_redacted():
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RedactingFilter())
    log = logging.getLogger("cybermulex.test.json")
    log.handlers = [handler]
    log.propagate = False
    log.warning("login with %s", "password=hunter2")
    try:
        raise RuntimeError("connect to postgresql://u:Pw123@h/db failed")
    except RuntimeError:
        log.error("failure", exc_info=True)
    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert lines[0]["level"] == "WARNING" and lines[0]["logger"] == "cybermulex.test.json"
    assert "hunter2" not in lines[0]["message"]
    assert "Pw123" not in lines[1]["exception"] and "Traceback" in lines[1]["exception"]

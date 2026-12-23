from __future__ import annotations

import os
from pathlib import Path
from typing import List, Literal, Optional
from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"
DATA_DIR = ARTIFACTS_DIR / "data"
MODELS_DIR = ARTIFACTS_DIR / "models"


# Development defaults. They are public (committed to the repository), so any deployment that keeps
# them can have its tokens forged or its demo login guessed; see config_security_warnings().
DEV_DEFAULT_SECRET_KEY = "cybermulex-local-dev-secret-key-9f4c2a1b8e7d6035"
DEV_DEFAULT_DEMO_PASSWORD = "CyberMule@2026"
MIN_SECRET_KEY_LENGTH = 32


class Settings(BaseSettings):
    """Application settings loaded from project-root .env file."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = f"sqlite:///{(BACKEND_DIR / 'cybermulex.db').as_posix()}"
    sqlite_fallback_url: str = f"sqlite:///{(BACKEND_DIR / 'cybermulex.db').as_posix()}"
    allow_sqlite_fallback: bool = True

    secret_key: str = DEV_DEFAULT_SECRET_KEY
    access_token_expire_minutes: int = Field(default=480, ge=5, le=10080)

    demo_investigator_username: str = "analyst"
    demo_investigator_password: str = DEV_DEFAULT_DEMO_PASSWORD
    demo_investigator_name: str = "Lead Investigator"
    # Create the demo lead investigator at startup if it does not exist. Turn off once named accounts
    # exist (scripts/manage_users.py, /api/admin/users).
    seed_demo_investigator: bool = True

    # ---- authentication hardening ----
    # Throttling (in-process, per API instance): all sign-in attempts per client IP, and failed attempts per
    # username (applied to unknown usernames too, so it does not reveal which accounts exist).
    auth_rate_limit_ip_attempts: int = Field(default=30, ge=1, le=10000)
    auth_rate_limit_ip_window_seconds: int = Field(default=300, ge=1, le=86400)
    auth_rate_limit_username_failures: int = Field(default=10, ge=1, le=10000)
    auth_rate_limit_username_window_seconds: int = Field(default=900, ge=1, le=86400)
    # Account lockout (stored in the database): consecutive failed passwords or MFA codes.
    auth_lockout_threshold: int = Field(default=5, ge=1, le=100)
    auth_lockout_minutes: int = Field(default=15, ge=1, le=1440)
    # How the client IP is taken for throttling and audit events. None: the address uvicorn resolved
    # (with --proxy-headers and --forwarded-allow-ips '*' this is the LEFTMOST X-Forwarded-For entry,
    # which a client can forge). N >= 1: the N-th entry from the right of X-Forwarded-For, i.e. the
    # address appended by the N-th trusted proxy. Verify the proxy chain before setting it.
    auth_trusted_proxy_hops: Optional[int] = Field(default=None, ge=1, le=5)
    password_min_length: int = Field(default=12, ge=8, le=72)
    # MFA (TOTP, RFC 6238). Secrets are encrypted at rest with a key derived from MFA_ENCRYPTION_KEY, or
    # from SECRET_KEY when it is empty (then rotating SECRET_KEY makes enrolled MFA unusable: reset MFA).
    mfa_encryption_key: str = ""
    mfa_issuer: str = Field(default="CyberMule X", min_length=1, max_length=64)
    mfa_required_roles: str = "admin"  # comma-separated roles that must enrol before using the app
    mfa_challenge_minutes: int = Field(default=5, ge=1, le=30)
    # Apply pending schema migrations at startup (app/migrations.py). Additive only.
    auto_migrate: bool = True
    # Largest accepted request body in bytes (413 above it). The largest legitimate request, a 4,000-character
    # note, is about 16 KiB at most; there are no uploads.
    max_request_body_bytes: int = Field(default=64 * 1024, ge=1024, le=10 * 1024 * 1024)

    random_seed: int = 42
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # ---- deployment (Render / production) ----
    # "production" enables strict validation (startup fails on unsafe configuration), HTTPS enforcement,
    # trusted-host checks, JSON logs and disables the interactive API docs.
    environment: Literal["development", "test", "production"] = "development"
    allowed_hosts: str = ""  # empty: local hosts in development; only RENDER_EXTERNAL_HOSTNAME in production
    force_https: Optional[bool] = None  # default: on in production
    enable_api_docs: Optional[bool] = None  # default: off in production
    log_level: str = "INFO"
    log_format: Optional[Literal["text", "json"]] = None  # default: json in production

    # ---- database pool (PostgreSQL; ignored for SQLite) ----
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)
    db_pool_timeout_seconds: int = Field(default=10, ge=1, le=120)
    db_pool_recycle_seconds: int = Field(default=1800, ge=60, le=86400)
    db_connect_timeout_seconds: int = Field(default=5, ge=1, le=60)
    db_statement_timeout_ms: int = Field(default=15000, ge=0, le=600000)

    risk_weight_cyber: float = 0.30
    risk_weight_financial: float = 0.30
    risk_weight_network: float = 0.40

    @field_validator("database_url", "sqlite_fallback_url")
    @classmethod
    def resolve_relative_sqlite(cls, value: str) -> str:
        # Resolve relative sqlite:///./file.db paths consistently against backend/
        prefix = "sqlite:///./"
        if value.startswith(prefix):
            rel_name = value[len(prefix) :]
            return f"sqlite:///{(BACKEND_DIR / rel_name).as_posix()}"
        return value

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]

    @property
    def allowed_host_list(self) -> List[str]:
        hosts = [h.strip().lower() for h in self.allowed_hosts.split(",") if h.strip()]
        if not hosts and not self.is_production:
            hosts = ["localhost", "127.0.0.1", "testserver"]  # local development and the test client
        # Render sets RENDER_EXTERNAL_HOSTNAME (e.g. cybermulex-api.onrender.com) for every web service.
        render_host = os.environ.get("RENDER_EXTERNAL_HOSTNAME", "").strip().lower()
        if render_host and render_host not in hosts:
            hosts.append(render_host)
        return hosts

    @property
    def mfa_required_role_set(self) -> frozenset[str]:
        return frozenset(r.strip() for r in self.mfa_required_roles.split(",") if r.strip())

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def https_required(self) -> bool:
        return self.is_production if self.force_https is None else self.force_https

    @property
    def docs_enabled(self) -> bool:
        return (not self.is_production) if self.enable_api_docs is None else self.enable_api_docs

    @property
    def json_logs(self) -> bool:
        return (self.log_format or ("json" if self.is_production else "text")) == "json"

    def validate_risk_weights(self) -> None:
        total = self.risk_weight_cyber + self.risk_weight_financial + self.risk_weight_network
        if abs(total - 1.0) > 1e-6:
            raise ValueError(
                f"Risk weights must sum to 1.0, got {total:.4f} "
                f"(cyber={self.risk_weight_cyber}, financial={self.risk_weight_financial}, "
                f"network={self.risk_weight_network})."
            )


settings = Settings()
settings.validate_risk_weights()

DATA_DIR.mkdir(parents=True, exist_ok=True)
MODELS_DIR.mkdir(parents=True, exist_ok=True)


def config_security_warnings(cfg: "Settings") -> list[str]:
    """Human-readable warnings for insecure configuration. Never includes the secret values themselves."""
    warnings: list[str] = []
    if cfg.secret_key == DEV_DEFAULT_SECRET_KEY:
        warnings.append(
            "SECRET_KEY is the public development default from app/config.py: anyone with the source can forge "
            "access tokens. Set a unique random SECRET_KEY in .env."
        )
    elif len(cfg.secret_key) < MIN_SECRET_KEY_LENGTH:
        warnings.append(f"SECRET_KEY is shorter than {MIN_SECRET_KEY_LENGTH} characters; use a long random value.")
    if unknown_roles(cfg.mfa_required_role_set):
        warnings.append("MFA_REQUIRED_ROLES names a role that does not exist; that entry requires nothing.")
    if cfg.is_production and cfg.seed_demo_investigator:
        warnings.append(
            "SEED_DEMO_INVESTIGATOR is on in production: the demo lead account is created at startup if missing. "
            "Turn it off once named accounts exist (scripts/manage_users.py)."
        )
    if cfg.seed_demo_investigator and cfg.demo_investigator_password == DEV_DEFAULT_DEMO_PASSWORD:
        warnings.append(
            "DEMO_INVESTIGATOR_PASSWORD is the public development default from app/config.py. Set your own value in .env."
        )
    return warnings


MIN_PRODUCTION_DEMO_PASSWORD_LENGTH = 12
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "0.0.0.0", "::1")


def production_config_errors(cfg: "Settings") -> list[str]:
    """Problems that must stop a production start. Messages name the setting, never its value."""
    if not cfg.is_production:
        return []
    errors: list[str] = []
    if cfg.secret_key == DEV_DEFAULT_SECRET_KEY or len(cfg.secret_key) < MIN_SECRET_KEY_LENGTH:
        errors.append(f"SECRET_KEY must be a unique random value of at least {MIN_SECRET_KEY_LENGTH} characters.")
    if cfg.seed_demo_investigator and (
        cfg.demo_investigator_password == DEV_DEFAULT_DEMO_PASSWORD
        or len(cfg.demo_investigator_password) < MIN_PRODUCTION_DEMO_PASSWORD_LENGTH
    ):
        errors.append(
            f"DEMO_INVESTIGATOR_PASSWORD must be your own value of at least {MIN_PRODUCTION_DEMO_PASSWORD_LENGTH} characters."
        )
    if not cfg.database_url.startswith(("postgresql", "postgres://")):
        errors.append("DATABASE_URL must point to PostgreSQL in production (SQLite files are lost on redeploy).")
    if cfg.allow_sqlite_fallback:
        errors.append("ALLOW_SQLITE_FALLBACK must be false in production (a silent fallback would lose data).")
    origins = cfg.cors_origin_list
    if not origins:
        errors.append("CORS_ORIGINS must list the frontend's https origin(s).")
    for origin in origins:
        parts = urlsplit(origin)
        if origin == "*" or parts.scheme != "https" or not parts.hostname or parts.hostname in _LOCAL_HOSTS or parts.path:
            errors.append("CORS_ORIGINS entries must be exact https origins such as https://app.example.com (no wildcards, paths or localhost).")
            break
    hosts = cfg.allowed_host_list
    if not hosts or "*" in hosts or any(h in _LOCAL_HOSTS for h in hosts):
        errors.append("ALLOWED_HOSTS must list the API's public hostname(s), e.g. cybermulex-api.onrender.com (no wildcards or localhost).")
    if not cfg.https_required:
        errors.append("FORCE_HTTPS must not be disabled in production.")
    if not cfg.mfa_encryption_key:
        # Without it, MFA secrets are encrypted with a key derived from SECRET_KEY, and rotating SECRET_KEY
        # (the way to end every session) would make every enrolled authenticator unusable.
        errors.append("MFA_ENCRYPTION_KEY must be set in production (a separate, stable random value).")
    elif len(cfg.mfa_encryption_key) < MIN_SECRET_KEY_LENGTH or cfg.mfa_encryption_key == cfg.secret_key:
        errors.append(f"MFA_ENCRYPTION_KEY, when set, must be a separate random value of at least {MIN_SECRET_KEY_LENGTH} characters.")
    if cfg.password_min_length < MIN_PRODUCTION_DEMO_PASSWORD_LENGTH:
        errors.append(f"PASSWORD_MIN_LENGTH must be at least {MIN_PRODUCTION_DEMO_PASSWORD_LENGTH} in production.")
    unknown_mfa_roles = unknown_roles(cfg.mfa_required_role_set)
    if unknown_mfa_roles:
        # A typo (e.g. "admins") would silently drop the MFA requirement for the intended role.
        errors.append(f"MFA_REQUIRED_ROLES contains unknown role(s) {sorted(unknown_mfa_roles)}; valid roles: {', '.join(_known_roles())}.")
    return errors


def _known_roles() -> tuple[str, ...]:
    from app.permissions import ROLES  # local import: permissions has no settings dependency, keep config import-light

    return ROLES


def unknown_roles(roles) -> set[str]:
    return set(roles) - set(_known_roles())

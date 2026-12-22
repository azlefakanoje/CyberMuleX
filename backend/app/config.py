from __future__ import annotations

from pathlib import Path
from typing import List

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"
DATA_DIR = ARTIFACTS_DIR / "data"
MODELS_DIR = ARTIFACTS_DIR / "models"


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

    secret_key: str = "cybermulex-local-dev-secret-key-9f4c2a1b8e7d6035"
    access_token_expire_minutes: int = Field(default=480, ge=5, le=10080)

    demo_investigator_username: str = "analyst"
    demo_investigator_password: str = "CyberMule@2026"
    demo_investigator_name: str = "Lead Investigator"

    random_seed: int = 42
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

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
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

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

"""Configuration security checks: public development defaults must never pass silently."""
from __future__ import annotations

import logging

from fastapi.testclient import TestClient

from app import config
from app.config import DEV_DEFAULT_DEMO_PASSWORD, DEV_DEFAULT_SECRET_KEY, Settings, config_security_warnings
from app.main import app


def _settings(**overrides) -> Settings:
    base = {"secret_key": "x" * 64, "demo_investigator_password": "a-unique-demo-password"}
    base.update(overrides)
    return Settings.model_construct(**base)


def test_secure_configuration_has_no_warnings():
    assert config_security_warnings(_settings()) == []


def test_public_default_secret_is_flagged():
    (warning,) = config_security_warnings(_settings(secret_key=DEV_DEFAULT_SECRET_KEY))
    assert "forge access tokens" in warning


def test_short_secret_is_flagged():
    (warning,) = config_security_warnings(_settings(secret_key="short-secret"))
    assert "shorter than 32" in warning


def test_public_default_demo_password_is_flagged():
    (warning,) = config_security_warnings(_settings(demo_investigator_password=DEV_DEFAULT_DEMO_PASSWORD))
    assert "DEMO_INVESTIGATOR_PASSWORD" in warning


def test_warnings_never_contain_the_secret_values():
    warnings = config_security_warnings(_settings(secret_key=DEV_DEFAULT_SECRET_KEY, demo_investigator_password=DEV_DEFAULT_DEMO_PASSWORD))
    assert len(warnings) == 2
    for w in warnings:
        assert DEV_DEFAULT_SECRET_KEY not in w and DEV_DEFAULT_DEMO_PASSWORD not in w


def test_startup_logs_the_warning(monkeypatch, caplog):
    monkeypatch.setattr(config.settings, "secret_key", DEV_DEFAULT_SECRET_KEY)
    with caplog.at_level(logging.WARNING, logger="cybermulex.api"):
        with TestClient(app):
            pass
    messages = [r.getMessage() for r in caplog.records if r.name == "cybermulex.api"]
    assert any("Insecure configuration" in m and "SECRET_KEY" in m for m in messages)
    assert not any(DEV_DEFAULT_SECRET_KEY in m for m in messages)

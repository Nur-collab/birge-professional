"""Production config guards: auth proxy secret and safe CORS fallback."""
import logging

import config
import pytest


def test_production_without_proxy_secret_fails(monkeypatch):
    monkeypatch.setattr(config, "IS_PRODUCTION", True)
    monkeypatch.setattr(config, "AUTH_PROXY_SECRET", "")

    with pytest.raises(RuntimeError, match="AUTH_PROXY_SECRET"):
        config.require_auth_proxy_secret()


def test_production_with_proxy_secret_starts(monkeypatch):
    monkeypatch.setattr(config, "IS_PRODUCTION", True)
    monkeypatch.setattr(config, "AUTH_PROXY_SECRET", "secret")

    config.require_auth_proxy_secret()


def test_development_without_proxy_secret_starts(monkeypatch):
    monkeypatch.setattr(config, "IS_PRODUCTION", False)
    monkeypatch.setattr(config, "AUTH_PROXY_SECRET", "")

    config.require_auth_proxy_secret()


def test_production_without_allowed_origins_warns(monkeypatch, caplog):
    monkeypatch.setattr(config, "IS_PRODUCTION", True)
    monkeypatch.setattr(config, "_USES_DEFAULT_ALLOWED_ORIGINS", True)
    monkeypatch.setattr(config, "ALLOWED_ORIGIN_REGEX", None)

    with caplog.at_level(logging.WARNING, logger="birge"):
        config.check_allowed_origins()

    assert "ALLOWED_ORIGINS" in caplog.text
    assert "birge-professional.vercel.app" in caplog.text


def test_production_with_explicit_allowed_origins_is_quiet(monkeypatch, caplog):
    monkeypatch.setattr(config, "IS_PRODUCTION", True)
    monkeypatch.setattr(config, "_USES_DEFAULT_ALLOWED_ORIGINS", False)
    monkeypatch.setattr(config, "ALLOWED_ORIGIN_REGEX", None)

    with caplog.at_level(logging.WARNING, logger="birge"):
        config.check_allowed_origins()

    assert "ALLOWED_ORIGINS is not set" not in caplog.text


def test_development_with_default_origins_starts(monkeypatch):
    monkeypatch.setattr(config, "IS_PRODUCTION", False)
    monkeypatch.setattr(config, "_USES_DEFAULT_ALLOWED_ORIGINS", True)
    monkeypatch.setattr(config, "ALLOWED_ORIGIN_REGEX", None)

    config.check_allowed_origins()


def test_production_fallback_is_canonical_only():
    origins = config._fallback_allowed_origins(True)

    assert origins == ["https://birge-professional.vercel.app"]
    assert "https://birge-nine.vercel.app" not in origins


def test_development_fallback_keeps_local_origins():
    origins = config._fallback_allowed_origins(False)

    assert "http://localhost:5173" in origins

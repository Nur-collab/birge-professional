from unittest.mock import patch

import sentry_sdk

import sentry_config
from sentry_config import capture_auth_proxy_fallback, init_sentry


def test_sentry_is_disabled_without_dsn(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    assert init_sentry() is False


def test_production_without_dsn_logs_critical(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    monkeypatch.setattr(sentry_config, "IS_PRODUCTION", True)

    with patch.object(sentry_config.logger, "critical") as critical:
        assert init_sentry() is False

    critical.assert_called_once()
    assert "SENTRY_DSN" in critical.call_args.args[0]


def test_development_without_dsn_stays_quiet(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    monkeypatch.setattr(sentry_config, "IS_PRODUCTION", False)

    with patch.object(sentry_config.logger, "critical") as critical:
        assert init_sentry() is False

    critical.assert_not_called()


def test_sentry_initializes_with_safe_defaults(monkeypatch):
    monkeypatch.setenv("SENTRY_DSN", "https://public@example.com/1")
    monkeypatch.setenv("SENTRY_ENVIRONMENT", "test")
    monkeypatch.setenv("SENTRY_TRACES_SAMPLE_RATE", "0.25")
    monkeypatch.setenv("SENTRY_RELEASE", "test-release")
    captured = {}
    monkeypatch.setattr(sentry_sdk, "init", lambda **kwargs: captured.update(kwargs))

    assert init_sentry() is True
    assert captured["dsn"] == "https://public@example.com/1"
    assert captured["environment"] == "test"
    assert captured["release"] == "test-release"
    assert captured["traces_sample_rate"] == 0.25
    assert "send_default_pii" not in captured
    assert captured["data_collection"] == {
        "user_info": False,
        "http_bodies": [],
        "cookies": {"mode": "off"},
        "http_headers": {"request": {"mode": "off"}},
        "url_query_params": {"mode": "off"},
        "graphql": {"document": False, "variables": False},
        "gen_ai": {"inputs": False, "outputs": False},
        "mcp": {"inputs": False, "outputs": False},
        "database_query_data": False,
        "queues": False,
        "stack_frame_variables": False,
    }
    assert captured["max_request_body_size"] == "never"
    assert captured["integrations"]


def test_sentry_init_options_are_accepted_by_installed_sdk(monkeypatch):
    monkeypatch.setenv("SENTRY_DSN", "https://public@example.com/1")
    monkeypatch.setenv("SENTRY_ENVIRONMENT", "test")
    captured = {}
    monkeypatch.setattr(sentry_sdk, "init", lambda **kwargs: captured.update(kwargs))

    assert init_sentry() is True

    # Real client construction catches removed or renamed SDK options that a
    # mocked init would silently accept (for example send_default_pii in 3.x).
    client = sentry_sdk.Client(**captured)
    client.close(timeout=0.1)
    assert client.options["data_collection"]["user_info"] is False
    assert client.options["data_collection"]["http_bodies"] == []


class _Scope:
    def __init__(self):
        self.level = None
        self.tags = {}
        self.fingerprint = None

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def set_level(self, level):
        self.level = level

    def set_tag(self, key, value):
        self.tags[key] = value

    def set_fingerprint(self, fingerprint):
        self.fingerprint = fingerprint


def test_auth_proxy_alert_is_an_error_with_a_stable_fingerprint(monkeypatch):
    scope = _Scope()
    messages = []
    monkeypatch.setattr(sentry_sdk, "new_scope", lambda: scope)
    monkeypatch.setattr(
        sentry_sdk, "capture_message", lambda message: messages.append(message)
    )

    capture_auth_proxy_fallback()

    assert scope.level == "error"
    assert scope.tags["auth.proxy"] == "unsigned"
    assert scope.fingerprint == ["auth-proxy-missing-origin-secret"]
    assert len(messages) == 1
    assert "ORIGIN_SECRET" in messages[0]

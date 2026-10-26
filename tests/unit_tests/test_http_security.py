"""Tests for authentication requirements of sensitive HTTP features."""

from __future__ import annotations

import pytest

from fast_domain.auth.config import AuthConfig
from fast_domain.config import FastDomainConfig


@pytest.mark.parametrize("feature", ["ai", "tasks", "errorlog"])
def test_sensitive_http_feature_requires_auth(feature: str):
    config = FastDomainConfig()
    getattr(config, feature).enable = True

    with pytest.raises(RuntimeError, match="Authentication must be enabled"):
        config.validate_http_security()


def test_sensitive_http_feature_accepts_working_auth():
    config = FastDomainConfig(
        auth=AuthConfig(enable=True, secret_key="test-auth-secret-that-is-at-least-32-bytes"),
    )
    config.ai.enable = True
    config.tasks.enable = True
    config.errorlog.enable = True

    config.validate_http_security()


def test_info_feature_requires_auth():
    config = FastDomainConfig()
    config.info.enable = True

    with pytest.raises(RuntimeError, match="Authentication must be enabled"):
        config.validate_http_security()


def test_application_assembly_rejects_sensitive_feature_without_auth(monkeypatch):
    config = FastDomainConfig()
    config.ai.enable = True

    monkeypatch.setattr("fast_domain._get_config", lambda: config)

    from fast_domain import create_app

    with pytest.raises(RuntimeError, match="Authentication must be enabled"):
        create_app()


def _errorlog_config(exec_env: str, *, persist_synchronously: bool) -> FastDomainConfig:
    config = FastDomainConfig(
        auth=AuthConfig(enable=True, secret_key="test-auth-secret-that-is-at-least-32-bytes"),
        exec_env=exec_env,
    )
    config.errorlog.enable = True
    config.errorlog.persist_synchronously = persist_synchronously
    return config


@pytest.mark.parametrize("exec_env", ["prod", "production", " Production "])
def test_production_rejects_synchronous_errorlog_persistence(exec_env: str):
    config = _errorlog_config(exec_env, persist_synchronously=True)

    with pytest.raises(RuntimeError, match="persist_synchronously"):
        config.validate_http_security()


@pytest.mark.parametrize("exec_env", ["dev", "staging"])
def test_non_production_only_warns_about_synchronous_errorlog_persistence(
    exec_env: str, caplog
):
    config = _errorlog_config(exec_env, persist_synchronously=True)

    with caplog.at_level("WARNING", logger="fast_domain.config"):
        config.validate_http_security()

    assert [record.levelname for record in caplog.records] == ["WARNING"]
    assert "persist_synchronously" in caplog.records[0].getMessage()


@pytest.mark.parametrize("exec_env", ["test", " Test "])
def test_test_environment_accepts_synchronous_errorlog_persistence_silently(
    exec_env: str, caplog
):
    config = _errorlog_config(exec_env, persist_synchronously=True)

    with caplog.at_level("WARNING", logger="fast_domain.config"):
        config.validate_http_security()

    assert caplog.records == []


@pytest.mark.parametrize("exec_env", ["prod", "dev"])
def test_asynchronous_errorlog_persistence_passes_without_warning(exec_env: str, caplog):
    config = _errorlog_config(exec_env, persist_synchronously=False)

    with caplog.at_level("WARNING", logger="fast_domain.config"):
        config.validate_http_security()

    assert caplog.records == []


def test_production_accepts_synchronous_persistence_while_errorlog_is_disabled():
    config = _errorlog_config("prod", persist_synchronously=True)
    config.errorlog.enable = False

    config.validate_http_security()


def test_application_assembly_rejects_synchronous_errorlog_persistence_in_production(
    monkeypatch,
):
    config = _errorlog_config("prod", persist_synchronously=True)

    monkeypatch.setattr("fast_domain._get_config", lambda: config)

    from fast_domain import create_app

    with pytest.raises(RuntimeError, match="persist_synchronously"):
        create_app()

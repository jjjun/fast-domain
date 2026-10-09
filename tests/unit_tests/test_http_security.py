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

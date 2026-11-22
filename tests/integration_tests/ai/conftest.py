"""Fixtures shared by the MCP mount integration tests.

A test module that needs a different body defines a fixture of the same name; it
overrides the one here. Nothing in this file may import ``mcp`` at module level (see
``tests/fixtures/ai_http.py``).
"""

from __future__ import annotations

import logging

import pytest

from fast_domain.ai.config import McpExternalAuthConfig
from fast_domain.config import config
from fast_domain.testing import mock_external_idp
from tests.fixtures.ai_http import GUARD_LOGGER_NAME, RESOURCE


@pytest.fixture
def ai_enabled():
    original = config.ai.enable
    original_registration = config.auth.allow_user_registration
    config.ai.enable = True
    config.auth.allow_user_registration = True
    try:
        yield
    finally:
        config.ai.enable = original
        config.auth.allow_user_registration = original_registration


@pytest.fixture
def idp(monkeypatch):
    return mock_external_idp(monkeypatch, audience=RESOURCE)


@pytest.fixture
def external_auth(monkeypatch, idp):
    external_auth = McpExternalAuthConfig(
        issuer=idp.issuer,
        jwks_url=idp.jwks_url,
        resource=RESOURCE,
        allowed_subjects=[idp.subject],
    )
    monkeypatch.setattr(config.ai, "external_auth", external_auth)
    return external_auth


@pytest.fixture
def guard_log(caplog):
    """Capture the guard logger at INFO."""
    with caplog.at_level(logging.INFO, logger=GUARD_LOGGER_NAME):
        yield caplog

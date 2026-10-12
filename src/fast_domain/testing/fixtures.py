"""Canonical pytest fixtures for fast-domain applications."""

import pytest

from .auth import auth_api_client, auth_client_factory
from .clients import api_client, test_client_factory
from .errorlog import synchronous_errorlog_capture as _synchronous_errorlog_capture


@pytest.fixture
def synchronous_errorlog_capture():
    with _synchronous_errorlog_capture() as logging_capture:
        yield logging_capture

__all__ = [
    "api_client",
    "auth_api_client",
    "auth_client_factory",
    "synchronous_errorlog_capture",
    "test_client_factory",
]

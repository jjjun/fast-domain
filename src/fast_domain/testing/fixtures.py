"""Canonical pytest fixtures for fast-domain applications."""

from .auth import auth_api_client, auth_client_factory
from .clients import api_client, test_client_factory

__all__ = [
    "api_client",
    "auth_api_client",
    "auth_client_factory",
    "test_client_factory",
]

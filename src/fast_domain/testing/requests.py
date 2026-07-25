"""FastAPI testing utilities for sharing a repom test session.

This module provides testing utilities for fast-domain projects:

Basic Testing:
    - create_test_client: Create TestClient with sync DB session
    - test_client_factory: Factory fixture for sync clients
    - api_client: Default app client (sync)

Authenticated Testing:
    - create_auth_test_client: Create TestClient with auth enabled
    - auth_client_factory: Factory fixture for auth clients
    - auth_api_client: Default app client with auth (async)

Helper Functions:
    - get_auth_headers: Generate auth headers from token
    - create_test_user_with_role: Create user and get token
    - authenticated_request: Make authenticated HTTP request

Examples:
    Basic CRUD testing::

        def test_list_users(api_client):
            response = api_client.get("/users")
            assert response.status_code == 200

    Authenticated testing::

        def test_get_current_user(auth_api_client):
            # Create user and get token
            auth_data = create_test_user_with_role(
                auth_api_client,
                role=UserRole.ADMIN
            )

            # Make authenticated request
            response = authenticated_request(
                auth_api_client,
                "GET",
                "/auth/me",
                auth_data["access_token"]
            )
            assert response.status_code == 200
"""

from __future__ import annotations

from typing import Any, Callable, Generator, Optional

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

try:  # noqa: SIM105 - import fallback is intentional
    from repom.database import get_db_session as _default_get_db_session
except ImportError as exc:  # pragma: no cover - repom is required at runtime
    raise ImportError(
        "repom is required to use fast_domain.testing utilities"
    ) from exc

try:
    from sqlalchemy.ext.asyncio import AsyncSession
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "sqlalchemy[asyncio] is required for authenticated testing"
    ) from exc


SessionDependency = Callable[[], Generator[Session, None, None]]
AsyncSessionDependency = Callable[[], Generator[AsyncSession, None, None]]
GenericDependency = Callable[..., Any]



def get_auth_headers(token: str) -> dict[str, str]:
    """Generate authentication headers from an access token.

    Args:
        token: JWT access token string.

    Returns:
        Dictionary with Authorization header.

    Examples::

        token = "eyJ0eXAiOiJKV1QiLCJhbGc..."
        headers = get_auth_headers(token)
        # {"Authorization": "Bearer eyJ0eXAiOiJKV1QiLCJhbGc..."}

        response = client.get("/auth/me", headers=headers)
    """
    return {"Authorization": f"Bearer {token}"}


def authenticated_request(
    client: TestClient,
    method: str,
    url: str,
    token: str,
    **kwargs: Any,
) -> Any:
    """Make an authenticated HTTP request with the provided token.

    This is a convenience wrapper around TestClient methods that automatically
    adds the Authorization header.

    Args:
        client: TestClient instance.
        method: HTTP method (GET, POST, PUT, DELETE, etc.).
        url: Request URL path.
        token: JWT access token.
        **kwargs: Additional arguments to pass to the request method
            (json, params, etc.).

    Returns:
        Response object from the request.

    Examples::

        def test_authenticated_endpoint(auth_api_client):
            # Get token
            auth_data = create_test_user_with_role(auth_api_client)
            token = auth_data["access_token"]

            # Make authenticated request
            response = authenticated_request(
                auth_api_client,
                "GET",
                "/auth/me",
                token
            )
            assert response.status_code == 200

            # With JSON body
            response = authenticated_request(
                auth_api_client,
                "POST",
                "/api/items",
                token,
                json={"name": "Test Item"}
            )
            assert response.status_code == 201
    """
    headers = kwargs.pop("headers", {})
    headers.update(get_auth_headers(token))

    request_method = getattr(client, method.lower())
    return request_method(url, headers=headers, **kwargs)

"""Public testing utilities and canonical pytest fixtures.

This package provides testing utilities for fast-domain projects:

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
    - mock_external_idp: Mock an external OAuth IdP for MCP external auth tests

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

from .auth import (
    _clear_auth_overrides,
    auth_api_client,
    auth_client_factory,
    create_auth_test_client,
    default_google_profile,
    mock_google_token_endpoint,
)
from .clients import (
    _clear_dependency_overrides,
    api_client,
    create_test_client,
    test_client_factory,
)
from .errorlog import synchronous_errorlog_capture
from .idp import MockExternalIdp, mock_external_idp
from .keys import rsa_test_key_pair
from .requests import authenticated_request, get_auth_headers
from .routes import iter_routes_with_dependencies, tenant_mount_for_path
from .users import (
    create_db_test_users,
    create_db_test_users_sync,
    create_test_user_with_role,
)

__all__ = [
    "MockExternalIdp",
    "_clear_auth_overrides",
    "_clear_dependency_overrides",
    "api_client",
    "auth_api_client",
    "auth_client_factory",
    "authenticated_request",
    "create_auth_test_client",
    "create_db_test_users",
    "create_db_test_users_sync",
    "create_test_client",
    "create_test_user_with_role",
    "default_google_profile",
    "get_auth_headers",
    "iter_routes_with_dependencies",
    "mock_external_idp",
    "mock_google_token_endpoint",
    "rsa_test_key_pair",
    "synchronous_errorlog_capture",
    "tenant_mount_for_path",
    "test_client_factory",
]

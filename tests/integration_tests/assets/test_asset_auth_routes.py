from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fast_domain.testing import authenticated_request, create_test_user_with_role

_ENDPOINTS = {
    "items": ("GET", "/assets/items", {}),
    "tags": ("GET", "/assets/tags", {}),
    "links": (
        "POST",
        "/assets/links",
        {"json": {"url": "https://example.com/auth-check", "title": "Auth Link"}},
    ),
    "youtube": (
        "POST",
        "/assets/youtubes",
        {
            "json": {
                "youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                "title": "Auth YouTube",
            }
        },
    ),
    "job-logs": ("GET", "/assets/job-logs", {}),
}

_AUTH_CASES = [
    pytest.param(endpoint, role, status, id=f"{endpoint}-{role}")
    for endpoint in _ENDPOINTS
    for role, status in (("anonymous", 401), ("user", 403), ("admin", 200))
]


@pytest.mark.parametrize(("endpoint", "role", "status_code"), _AUTH_CASES)
def test_asset_routers_require_admin_authentication(
    assets_auth_client: TestClient,
    youtube_metadata_stub,
    endpoint: str,
    role: str,
    status_code: int,
):
    method, path, request_kwargs = _ENDPOINTS[endpoint]
    if role == "anonymous":
        response = assets_auth_client.request(method, path, **request_kwargs)
    else:
        user_auth = create_test_user_with_role(
            assets_auth_client,
            email=f"assets-{endpoint}-{role}@example.com",
            role=role,
        )
        response = authenticated_request(
            assets_auth_client,
            method,
            path,
            user_auth["access_token"],
            **request_kwargs,
        )

    assert response.status_code == status_code

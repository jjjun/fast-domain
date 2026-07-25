"""Integration tests for the ai feature mount, auth, and tool discovery."""

from __future__ import annotations

import pytest

# The ai feature requires the optional `ai` extra (mcp). Skip the whole module
# when it is not installed so full-suite collection stays green in a dev
# checkout without the extra. Install with: uv sync --extra ai
pytest.importorskip("mcp")

from fastapi import FastAPI
from starlette.routing import Mount

from fast_domain.ai import registry
from fast_domain.ai.api import ai_lifespan, register_ai_tools, setup_ai_feature
from fast_domain.config import config
from fast_domain.testing import authenticated_request, create_test_user_with_role

_INIT_BODY = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1.0"},
    },
}
_MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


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
def isolated_registry():
    saved = dict(registry._REGISTRY)
    try:
        yield
    finally:
        registry._REGISTRY.clear()
        registry._REGISTRY.update(saved)


def _mount_paths(app: FastAPI) -> list[str]:
    return [route.path for route in app.router.routes if isinstance(route, Mount)]


def test_router_path_present_only_when_enabled():
    config.ai.enable = True
    try:
        assert "fast_domain.ai.api" in config.get_router_paths()
    finally:
        config.ai.enable = False
    assert "fast_domain.ai.api" not in config.get_router_paths()


def test_setup_ai_feature_mounts_at_configured_path(ai_enabled):
    app = FastAPI()
    setup_ai_feature(app, config)
    assert config.ai.mount_path in _mount_paths(app)


def test_setup_ai_feature_mount_is_idempotent(ai_enabled):
    app = FastAPI()
    setup_ai_feature(app, config)
    setup_ai_feature(app, config)
    assert _mount_paths(app).count(config.ai.mount_path) == 1


def test_tool_discovery_imports_configured_packages(ai_enabled, isolated_registry):
    original_packages = config.ai.tool_packages
    config.ai.tool_packages = ["tests.fixtures.ai_tools_pkg"]
    try:
        register_ai_tools(config)
    finally:
        config.ai.tool_packages = original_packages

    names = [t.name for t in registry.get_registered_tools()]
    # Built-in tools register too.
    assert "list_task_logs" in names
    assert "list_task_health" in names
    # Downstream package tool appears via import side effect.
    assert "fake_downstream_tool" in names


def test_mcp_mount_rejects_unauthenticated(ai_enabled, auth_client_factory):
    app = FastAPI(lifespan=ai_lifespan)
    client = auth_client_factory(app)
    with client:
        response = client.post("/mcp", json=_INIT_BODY, headers=_MCP_HEADERS)
    assert response.status_code == 401


def test_mcp_mount_rejects_invalid_token(ai_enabled, auth_client_factory):
    app = FastAPI(lifespan=ai_lifespan)
    client = auth_client_factory(app)
    with client:
        response = client.post(
            "/mcp",
            json=_INIT_BODY,
            headers={**_MCP_HEADERS, "Authorization": "Bearer not-a-real-token"},
        )
    assert response.status_code == 401


def test_mcp_mount_forbids_non_admin_user(ai_enabled, auth_client_factory):
    from fast_domain.auth.api.routes import create_auth_router

    app = FastAPI(lifespan=ai_lifespan)
    app.include_router(create_auth_router())
    client = auth_client_factory(app)
    with client:
        user_auth = create_test_user_with_role(
            client, email="mcp-user@example.com", role="user"
        )
        response = authenticated_request(
            client, "POST", "/mcp", user_auth["access_token"],
            json=_INIT_BODY, headers=dict(_MCP_HEADERS),
        )
    assert response.status_code == 403


def test_mcp_mount_allows_admin_user(ai_enabled, auth_client_factory):
    from fast_domain.auth.api.routes import create_auth_router

    app = FastAPI(lifespan=ai_lifespan)
    app.include_router(create_auth_router())
    client = auth_client_factory(app)
    with client:
        admin_auth = create_test_user_with_role(
            client, email="mcp-admin@example.com", role="admin"
        )
        response = authenticated_request(
            client, "POST", "/mcp", admin_auth["access_token"],
            json=_INIT_BODY, headers=dict(_MCP_HEADERS),
        )
    assert response.status_code == 200
    assert response.json()["result"]["serverInfo"]["name"] == "fast-domain-ai"

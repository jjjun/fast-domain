"""Integration tests: the exact MCP mount path reaches the guard without a redirect.

A Starlette mount matches ``<path>/...`` only, so ``POST /mcp`` used to be
answered with a ``307`` to ``/mcp/``. ``TestClient`` follows redirects by
default, which hid that, so every request here sets ``follow_redirects=False``.
"""

from __future__ import annotations

import pytest

# The ai feature requires the optional `ai` extra (mcp). Skip the whole module
# when it is not installed so full-suite collection stays green in a dev
# checkout without the extra.
pytest.importorskip("mcp")

from fastapi import FastAPI
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from starlette.routing import Mount
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fast_domain.ai import registry
from fast_domain.ai.api import ai_lifespan, setup_ai_feature
from fast_domain.ai.api.auth_guard import AuthGuardASGIApp
from fast_domain.ai.config import McpExternalAuthConfig
from fast_domain.config import config
from fast_domain.testing import create_test_user_with_role, mock_external_idp

RESOURCE = "https://api.example.test/mcp"
METADATA_URL = "https://api.example.test/.well-known/oauth-protected-resource/mcp"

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
_LIST_TOOLS_BODY = {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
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


def _build_app() -> FastAPI:
    from fast_domain.auth.api.routes import create_auth_router

    app = FastAPI(lifespan=ai_lifespan)
    app.include_router(create_auth_router())
    return app


def _post(client, path, body=_INIT_BODY, token=None):
    headers = dict(_MCP_HEADERS)
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    return client.post(path, json=body, headers=headers, follow_redirects=False)


def _admin_token(client) -> str:
    admin_auth = create_test_user_with_role(
        client, email="mcp-exact-admin@example.com", role="admin"
    )
    return admin_auth["access_token"]


def _mounts(app: FastAPI) -> list[Mount]:
    return [route for route in app.router.routes if isinstance(route, Mount)]


def _exact_routes(app: FastAPI, path: str) -> list:
    return [
        route
        for route in app.router.routes
        if not isinstance(route, Mount) and getattr(route, "path", None) == path
    ]


# --- external_auth unset ------------------------------------------------------------


def test_anonymous_post_to_the_exact_path_is_a_401_without_a_redirect(
    ai_enabled, auth_client_factory
):
    client = auth_client_factory(_build_app())
    with client:
        exact = _post(client, "/mcp")
        slashed = _post(client, "/mcp/")

    assert exact.status_code == 401
    assert "location" not in exact.headers
    assert "www-authenticate" not in exact.headers
    # What `/mcp/` answered before this change is what `/mcp` answers now.
    assert slashed.status_code == 401
    assert exact.headers == slashed.headers
    assert exact.content == slashed.content


@pytest.mark.parametrize("method", ["GET", "DELETE"])
def test_anonymous_get_and_delete_on_the_exact_path_reach_the_guard(
    ai_enabled, auth_client_factory, method
):
    client = auth_client_factory(_build_app())
    with client:
        exact = client.request(method, "/mcp", follow_redirects=False)
        slashed = client.request(method, "/mcp/", follow_redirects=False)

    assert exact.status_code == 401
    assert "location" not in exact.headers
    assert exact.headers == slashed.headers
    assert exact.content == slashed.content


def test_admin_token_is_accepted_on_the_exact_path_and_the_slashed_path(
    ai_enabled, auth_client_factory
):
    client = auth_client_factory(_build_app())
    with client:
        token = _admin_token(client)
        responses = [_post(client, path, token=token) for path in ("/mcp", "/mcp/")]

    for response in responses:
        assert response.status_code == 200
        assert response.json()["result"]["serverInfo"]["name"] == "fast-domain-ai"


def test_non_admin_token_is_forbidden_on_the_exact_path(
    ai_enabled, auth_client_factory
):
    client = auth_client_factory(_build_app())
    with client:
        user_auth = create_test_user_with_role(
            client, email="mcp-exact-user@example.com", role="user"
        )
        response = _post(client, "/mcp", token=user_auth["access_token"])

    assert response.status_code == 403


def test_tools_list_through_the_exact_path_returns_the_registered_tools(
    ai_enabled, auth_client_factory, isolated_registry
):
    registry.register_tool(
        registry.ToolDefinition(
            name="exact_path_probe",
            description="Probe tool for the exact mount path test.",
            input_schema={"type": "object", "properties": {}},
            handler=lambda arguments: {},
        )
    )
    client = auth_client_factory(_build_app())
    with client:
        token = _admin_token(client)
        response = _post(client, "/mcp", body=_LIST_TOOLS_BODY, token=token)
        expected = sorted(tool.name for tool in registry.get_registered_tools())

    assert response.status_code == 200
    names = sorted(tool["name"] for tool in response.json()["result"]["tools"])
    assert "exact_path_probe" in names
    assert names == expected


# --- external_auth set ----------------------------------------------------------------


def test_anonymous_post_to_the_exact_path_gets_the_challenge(
    ai_enabled, auth_client_factory, external_auth
):
    client = auth_client_factory(_build_app())
    with client:
        exact = _post(client, "/mcp")
        slashed = _post(client, "/mcp/")

    assert exact.status_code == 401
    assert "location" not in exact.headers
    assert exact.headers["www-authenticate"] == f'Bearer resource_metadata="{METADATA_URL}"'
    assert exact.headers == slashed.headers
    assert exact.content == slashed.content


def test_external_token_is_accepted_on_the_exact_path(
    ai_enabled, auth_client_factory, external_auth, idp
):
    client = auth_client_factory(_build_app())
    with client:
        exact = _post(client, "/mcp", token=idp.mint())
        slashed = _post(client, "/mcp/", token=idp.mint())

    assert exact.status_code == 200
    assert exact.json()["result"]["serverInfo"]["name"] == "fast-domain-ai"
    assert slashed.status_code == 200


def test_admin_token_is_accepted_on_the_exact_path_with_external_auth_set(
    ai_enabled, auth_client_factory, external_auth, idp
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post(client, "/mcp", token=_admin_token(client))

    assert response.status_code == 200
    assert idp.fetched_urls == []


# --- other paths ----------------------------------------------------------------------


def test_the_route_is_exact(ai_enabled, auth_client_factory):
    client = auth_client_factory(_build_app())
    with client:
        response = _post(client, "/mcpx")

    assert response.status_code == 404
    assert "location" not in response.headers


def test_a_custom_mount_path_serves_its_exact_path_without_a_redirect(
    ai_enabled, auth_client_factory, monkeypatch
):
    monkeypatch.setattr(config.ai, "mount_path", "/internal/mcp")
    client = auth_client_factory(_build_app())
    with client:
        exact = _post(client, "/internal/mcp")
        slashed = _post(client, "/internal/mcp/")
        default = _post(client, "/mcp")

    assert exact.status_code == 401
    assert "location" not in exact.headers
    assert slashed.status_code == 401
    assert exact.content == slashed.content
    assert default.status_code == 404
    assert "location" not in default.headers


def test_a_mount_path_with_a_trailing_slash_behaves_like_the_bare_path(
    ai_enabled, auth_client_factory, monkeypatch
):
    monkeypatch.setattr(config.ai, "mount_path", "/mcp/")
    client = auth_client_factory(_build_app())
    with client:
        anonymous = [_post(client, path) for path in ("/mcp", "/mcp/")]
        # Creating the user sets a login cookie, so it comes after the anonymous calls.
        token = _admin_token(client)
        admin = [_post(client, path, token=token) for path in ("/mcp", "/mcp/")]

    for response in anonymous:
        assert response.status_code == 401
        assert "location" not in response.headers
    for response in admin:
        assert response.status_code == 200


# --- route registration ----------------------------------------------------------------


def test_setup_registers_one_mount_and_one_exact_route(ai_enabled):
    app = FastAPI()

    setup_ai_feature(app, config)
    setup_ai_feature(app, config)

    (mount,) = _mounts(app)
    (route,) = _exact_routes(app, "/mcp")
    assert mount.path == "/mcp"
    # One guard instance serves both, so both use the same external_auth bundle.
    assert isinstance(route.endpoint, AuthGuardASGIApp)
    assert route.endpoint is mount.app
    # `methods` is None: the route answers every HTTP method.
    assert route.methods is None


def test_setup_with_a_trailing_slash_mount_path_is_idempotent(ai_enabled, monkeypatch):
    monkeypatch.setattr(config.ai, "mount_path", "/mcp/")
    app = FastAPI()

    setup_ai_feature(app, config)
    setup_ai_feature(app, config)

    assert len(_mounts(app)) == 1
    assert len(_exact_routes(app, "/mcp")) == 1


def test_a_root_mount_adds_no_exact_route(ai_enabled, monkeypatch):
    monkeypatch.setattr(config.ai, "mount_path", "/")
    app = FastAPI()
    routes_before = len(app.router.routes)

    setup_ai_feature(app, config)

    assert len(_mounts(app)) == 1
    assert len(app.router.routes) == routes_before + 1


def test_the_exact_route_is_not_in_the_openapi_schema(ai_enabled):
    app = FastAPI()

    setup_ai_feature(app, config)

    assert "/mcp" not in app.openapi()["paths"]
    assert "/mcp/" not in app.openapi()["paths"]


def test_websocket_to_the_exact_path_is_refused_without_reaching_the_child_app(
    ai_enabled, monkeypatch
):
    session_requests = []

    async def record_session_request(self, scope, receive, send):
        session_requests.append(scope)
        raise AssertionError("WebSocket scope reached the MCP session manager")

    monkeypatch.setattr(
        StreamableHTTPSessionManager, "handle_request", record_session_request
    )
    app = FastAPI(lifespan=ai_lifespan)

    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/mcp"):
                pytest.fail("WebSocket upgrade on the exact path was accepted")

    assert session_requests == []

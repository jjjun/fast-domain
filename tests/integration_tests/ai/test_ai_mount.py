"""Integration tests for the ai feature mount, auth, and tool discovery."""

from __future__ import annotations

from importlib import import_module, reload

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
from fast_domain.ai.api import ai_lifespan, register_ai_tools, setup_ai_feature
from fast_domain.ai.api.auth_guard import AuthGuardASGIApp
from fast_domain.config import config
from fast_domain.testing import authenticated_request, create_test_user_with_role
from tests.fixtures.ai_http import INIT_BODY, MCP_HEADERS, build_app


def _mount_paths(app: FastAPI) -> list[str]:
    return [route.path for route in app.router.routes if isinstance(route, Mount)]


def _initialize(client, idp):
    headers = {**MCP_HEADERS, "Authorization": f"Bearer {idp.mint()}"}
    return client.post("/mcp", json=INIT_BODY, headers=headers)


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


async def test_auth_guard_rejects_websocket_without_calling_child_app():
    child_calls = []
    sent_messages = []

    async def child_app(scope, receive, send):
        child_calls.append(scope)

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        sent_messages.append(message)

    guard = AuthGuardASGIApp(child_app)
    await guard({"type": "websocket"}, receive, send)

    assert child_calls == []
    assert sent_messages == [{"type": "websocket.close", "code": 1008}]


async def test_auth_guard_ignores_other_non_http_scopes():
    child_calls = []
    sent_messages = []

    async def child_app(scope, receive, send):
        child_calls.append(scope)

    async def receive():
        pytest.fail("Non-HTTP scope should not read a message")

    async def send(message):
        sent_messages.append(message)

    guard = AuthGuardASGIApp(child_app)
    await guard({"type": "lifespan"}, receive, send)

    assert child_calls == []
    assert sent_messages == []


def test_tool_discovery_imports_configured_packages(ai_enabled, isolated_registry):
    original_packages = config.ai.tool_packages
    config.ai.tool_packages = ["tests.fixtures.ai_tools_pkg"]
    try:
        register_ai_tools(config)
    finally:
        config.ai.tool_packages = original_packages
    reload(import_module("fast_domain.ai.tools.task_logs"))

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
        response = client.post("/mcp", json=INIT_BODY, headers=MCP_HEADERS)
    assert response.status_code == 401


def test_mcp_mount_rejects_unauthenticated_websocket_without_session_request(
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
        with pytest.raises(WebSocketDisconnect) as exc_info:
            with client.websocket_connect(f"{config.ai.mount_path.rstrip('/')}/"):
                pytest.fail("Unauthenticated WebSocket upgrade was accepted")

    assert exc_info.value.code == 1008
    assert session_requests == []


def test_mcp_mount_rejects_invalid_token(ai_enabled, auth_client_factory):
    app = FastAPI(lifespan=ai_lifespan)
    client = auth_client_factory(app)
    with client:
        response = client.post(
            "/mcp",
            json=INIT_BODY,
            headers={**MCP_HEADERS, "Authorization": "Bearer not-a-real-token"},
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
            json=INIT_BODY, headers=dict(MCP_HEADERS),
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
            json=INIT_BODY, headers=dict(MCP_HEADERS),
        )
    assert response.status_code == 200
    assert response.json()["result"]["serverInfo"]["name"] == "fast-domain-ai"


def test_two_apps_in_one_process_serve_their_own_default_mount(
    ai_enabled, auth_client_factory, external_auth, idp
):
    first = auth_client_factory(build_app())
    second = auth_client_factory(build_app())

    with first:
        with second:
            while_both_run = [_initialize(first, idp), _initialize(second, idp)]
        after_the_second_stopped = _initialize(first, idp)

    assert [response.status_code for response in while_both_run] == [200, 200]
    assert after_the_second_stopped.status_code == 200
    assert (
        after_the_second_stopped.json()["result"]["serverInfo"]["name"]
        == "fast-domain-ai"
    )


def test_a_stopped_app_answers_503_while_another_app_still_runs(
    ai_enabled, auth_client_factory, external_auth, idp
):
    first = auth_client_factory(build_app())
    second = auth_client_factory(build_app())

    with first:
        with second:
            pass
        stopped = _initialize(second, idp)
        running = _initialize(first, idp)

    assert stopped.status_code == 503
    assert stopped.content == b'{"detail":"MCP server is not running"}'
    assert running.status_code == 200


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("instructions", ""),
        ("instructions", 7),
        ("tool_result_text", "pretty"),
        ("tool_image_max_bytes", "1048576"),
    ],
)
def test_setup_rejects_invalid_server_settings_before_mounting(
    ai_enabled, isolated_registry, monkeypatch, name, value
):
    from fastapi import FastAPI

    from fast_domain.ai import registry
    from fast_domain.ai.api import setup_ai_feature
    from fast_domain.config import config

    monkeypatch.setattr(config.ai, name, value)
    app = FastAPI()

    with pytest.raises(RuntimeError, match="Invalid config.ai: " + name):
        setup_ai_feature(app, config)

    assert registry.get_registered_tools() == ()
    assert not [route for route in app.routes if getattr(route, "path", "") == "/mcp"]

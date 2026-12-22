"""Integration tests for the mounts that serve toolsets.

``config.ai.server_factory`` gives the default mount its server and
``build_entry`` gives one to an extra mount: one toolset behind both, each with
its own guard and its own connection.
"""

from __future__ import annotations

import pytest

# The ai feature requires the optional `ai` extra (mcp).
pytest.importorskip("mcp")

from fast_domain.ai.config import McpExternalAuthConfig, McpMount
from fast_domain.ai.registry import mcp_tool
from fast_domain.config import config
from tests.fixtures.ai_http import INIT_BODY, MCP_HEADERS, build_app
from tests.fixtures.ai_server_factories import EVENTS

FACTORIES = "tests.fixtures.ai_server_factories"
SHOP_PATH = "/stores/a/mcp"
SHOP_RESOURCE = "https://api.example.test" + SHOP_PATH
STARTED = ["build", "open trial", "open a"]
STOPPED = ["close a", "close trial"]


@pytest.fixture(autouse=True)
def entry_mounts(ai_enabled, isolated_registry, external_auth, idp, monkeypatch):
    """The default mount from a factory, and an extra mount from ``build_entry``."""
    EVENTS.clear()
    monkeypatch.setattr(config.ai, "expose_builtin_task_log_tools", False)
    monkeypatch.setattr(config.ai, "expose_builtin_error_log_tools", False)
    monkeypatch.setattr(config.ai, "instructions", "The configured instructions.")
    monkeypatch.setattr(config.ai, "server_factory", f"{FACTORIES}:create_server")
    shop = McpMount(
        name="a",
        path=SHOP_PATH,
        app_factory=f"{FACTORIES}:create_shop_mount",
        external_auth=McpExternalAuthConfig(
            issuer=idp.issuer,
            jwks_url=idp.jwks_url,
            resource=SHOP_RESOURCE,
            allowed_subjects=[idp.subject],
        ),
        params={"shop": "a"},
    )
    monkeypatch.setattr(config.ai, "mounts", [shop])
    yield
    EVENTS.clear()


def _post(client, path, token, body):
    headers = {**MCP_HEADERS, "Authorization": f"Bearer {token}"}
    return client.post(path, json=body, headers=headers)


def _shop_name(client, path, token):
    body = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {"name": "shop_name", "arguments": {}},
    }
    response = _post(client, path, token, body)
    assert response.status_code == 200, response.text
    return response.json()["result"]["content"][0]["text"]


def test_one_toolset_is_served_at_two_mounts(auth_client_factory, idp):
    default_token, shop_token = idp.mint(), idp.mint(aud=SHOP_RESOURCE)

    with auth_client_factory(build_app()) as client:
        default = _post(client, "/mcp", default_token, INIT_BODY).json()["result"]
        shop = _post(client, SHOP_PATH, shop_token, INIT_BODY).json()["result"]
        names = [
            _shop_name(client, "/mcp", default_token),
            _shop_name(client, SHOP_PATH, shop_token),
        ]
        crossed = [
            _post(client, SHOP_PATH, default_token, INIT_BODY).status_code,
            _post(client, "/mcp", shop_token, INIT_BODY).status_code,
        ]

    assert default["serverInfo"]["name"] == "trial"
    assert default["instructions"] == "The configured instructions."
    assert shop["serverInfo"]["name"] == "a"
    assert shop["instructions"] == "The shop a."
    assert names == ["trial", "a"]
    # The token of one mount opens no other one.
    assert crossed == [401, 401]


def test_the_same_app_can_start_again(auth_client_factory, idp):
    app = build_app()

    for _ in range(2):
        EVENTS.clear()
        with auth_client_factory(app) as client:
            assert _shop_name(client, "/mcp", idp.mint()) == "trial"
            assert EVENTS == STARTED
        assert EVENTS == STARTED + STOPPED


def test_a_forgotten_tool_stops_the_startup(auth_client_factory):
    mcp_tool("forgotten", "Text.", {"type": "object"})(lambda arguments: {})

    with pytest.raises(RuntimeError, match="config.ai.server_factory .*'forgotten'"):
        with auth_client_factory(build_app()):
            pass

    assert "open trial" not in EVENTS and "open a" not in EVENTS

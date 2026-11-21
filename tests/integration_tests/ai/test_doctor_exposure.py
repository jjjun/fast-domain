"""Integration tests: ``ai.doctor`` exposure check against the real app.

A small ASGI wrapper plays the forwarder in front of the app. The doctor runs with
injected ``TestClient`` instances (redirects off): the app itself is the "local"
server, the wrapper is the "public host". No socket is opened.
"""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest

# The ai feature requires the optional `ai` extra (mcp). Skip the whole module
# when it is not installed so full-suite collection stays green in a dev
# checkout without the extra.
pytest.importorskip("mcp")

from fastapi import FastAPI
from starlette.responses import PlainTextResponse
from starlette.testclient import TestClient

from fast_domain.ai.api import ai_lifespan
from fast_domain.ai.api.protected_resource import public_paths
from fast_domain.ai.config import McpExternalAuthConfig, McpMount
from fast_domain.ai.ops.doctor import run_ai_doctor
from fast_domain.config import config
from fast_domain.testing import mock_external_idp

RESOURCE = "https://api.example.test/mcp"
BASE_URL = "https://api.example.test"
LOCAL_URL = "http://127.0.0.1:8110"
SHOP_PATH = "/shop/mcp"
SHOP_RESOURCE = f"{BASE_URL}{SHOP_PATH}"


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
def external_auth(monkeypatch):
    idp = mock_external_idp(monkeypatch, audience=RESOURCE)
    external_auth = McpExternalAuthConfig(
        issuer=idp.issuer,
        jwks_url=idp.jwks_url,
        resource=RESOURCE,
        allowed_subjects=[idp.subject],
    )
    monkeypatch.setattr(config.ai, "external_auth", external_auth)
    return external_auth


@pytest.fixture
def local_client(ai_enabled, external_auth, auth_client_factory):
    """The real app, entered so that its lifespan has run."""
    from fast_domain.auth.api.routes import create_auth_router

    app = FastAPI(lifespan=ai_lifespan)
    app.include_router(create_auth_router())
    client = auth_client_factory(app)
    client.follow_redirects = False
    with client:
        yield client


def _forwarder(app, passes: Callable[[str], bool]) -> TestClient:
    """A client of a forwarder that passes the paths ``passes`` accepts to ``app``."""

    async def forward(scope, receive, send):
        if passes(scope["path"]):
            await app(scope, receive, send)
            return
        await PlainTextResponse("no route", status_code=404)(scope, receive, send)

    return TestClient(forward, follow_redirects=False)


def _diagnose(
    local_client: TestClient, probe_client: TestClient, mount: str | None = None
):
    def not_found(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(not_found)) as idp_client:
        return run_ai_doctor(
            config,
            mount=mount,
            base_url=BASE_URL,
            local_url=LOCAL_URL,
            idp_client=idp_client,
            probe_client=probe_client,
            local_client=local_client,
        )


def _line(diagnostics, name: str):
    found = [item for item in diagnostics if item.name == name]
    assert len(found) == 1, f"{name}: {[(item.level, item.message) for item in found]}"
    return found[0]


def test_a_forwarder_that_passes_exactly_the_public_paths_is_ok(
    local_client, external_auth
):
    public = set(public_paths(external_auth))
    probe_client = _forwarder(local_client.app, lambda path: path in public)

    diagnostics = _diagnose(local_client, probe_client)

    exposure = _line(diagnostics, "exposure")
    assert exposure.level == "ok", exposure.message
    assert _line(diagnostics, "metadata route").level == "ok"
    assert _line(diagnostics, "challenge").level == "ok"
    assert _line(diagnostics, "public paths").level == "hint"


def test_a_forwarder_that_passes_everything_fails(local_client):
    probe_client = _forwarder(local_client.app, lambda path: True)

    diagnostics = _diagnose(local_client, probe_client)

    exposure = _line(diagnostics, "exposure")
    assert exposure.level == "fail"
    assert "/openapi.json (HTTP 200)" in exposure.message
    assert "/docs (HTTP 200)" in exposure.message
    assert "/redoc (HTTP 200)" in exposure.message
    assert "(HTTP 404)" in exposure.message


def test_a_forwarder_that_passes_every_path_containing_the_mcp_path_warns(
    local_client,
):
    probe_client = _forwarder(local_client.app, lambda path: "/mcp" in path)

    diagnostics = _diagnose(local_client, probe_client)

    exposure = _line(diagnostics, "exposure")
    assert exposure.level == "warn", exposure.message
    assert "prefix or a suffix" in exposure.message
    assert exposure.message.count("ai-doctor-probe") == 2


@pytest.fixture
def extra_mount(monkeypatch, external_auth):
    """An extra mount on the origin of the default mount, with its own resource."""
    mount = McpMount(
        name="shop",
        path=SHOP_PATH,
        app_factory="tests.fixtures.ai_mount_factories:create_probe_mount",
        external_auth=McpExternalAuthConfig(
            issuer=external_auth.issuer,
            jwks_url=external_auth.jwks_url,
            resource=SHOP_RESOURCE,
            allowed_subjects=list(external_auth.allowed_subjects),
        ),
    )
    monkeypatch.setattr(config.ai, "mounts", [mount])
    return mount


@pytest.fixture
def two_mounts_client(extra_mount, local_client):
    """``local_client`` built after the extra mount is configured."""
    return local_client


def test_a_forwarder_that_passes_the_paths_of_both_mounts_is_ok_for_each_run(
    two_mounts_client, extra_mount, external_auth
):
    public = {
        *public_paths(external_auth),
        *public_paths(extra_mount.external_auth),
    }
    assert len(public) == 4
    probe_client = _forwarder(two_mounts_client.app, lambda path: path in public)

    for mount in (None, "shop"):
        diagnostics = _diagnose(two_mounts_client, probe_client, mount=mount)

        exposure = _line(diagnostics, "exposure")
        assert exposure.level == "ok", (mount, exposure.message)
        assert _line(diagnostics, "metadata route").level == "ok"
        assert _line(diagnostics, "challenge").level == "ok"
        assert _line(diagnostics, "mount config").level == "ok"
        hint = _line(diagnostics, "public paths")
        assert all(path in hint.message for path in public)


def test_a_forwarder_that_passes_everything_fails_and_names_both_mounts(
    two_mounts_client, extra_mount, external_auth
):
    probe_client = _forwarder(two_mounts_client.app, lambda path: True)

    diagnostics = _diagnose(two_mounts_client, probe_client, mount="shop")

    exposure = _line(diagnostics, "exposure")
    assert exposure.level == "fail"
    for path in (*public_paths(external_auth), *public_paths(extra_mount.external_auth)):
        assert path in exposure.message
    assert "/openapi.json (HTTP 200)" in exposure.message


def test_a_forwarder_without_the_mount_paths_fails_the_routes_of_that_mount(
    two_mounts_client, external_auth
):
    public = set(public_paths(external_auth))
    probe_client = _forwarder(two_mounts_client.app, lambda path: path in public)

    default = _diagnose(two_mounts_client, probe_client)
    shop = _diagnose(two_mounts_client, probe_client, mount="shop")

    assert _line(default, "challenge").level == "ok"
    assert _line(shop, "metadata route").level == "fail"
    assert _line(shop, "challenge").level == "fail"

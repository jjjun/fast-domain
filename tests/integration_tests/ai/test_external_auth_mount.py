"""Integration tests for the MCP mount with an external IdP (OAuth protected resource)."""

from __future__ import annotations

import httpx
import pytest

# The ai feature requires the optional `ai` extra (mcp). Skip the whole module
# when it is not installed so full-suite collection stays green in a dev
# checkout without the extra.
pytest.importorskip("mcp")

from fastapi import FastAPI
from starlette.routing import Mount

from fast_domain.ai.api import ai_lifespan, setup_ai_feature
from fast_domain.ai.config import McpExternalAuthConfig
from fast_domain.config import config
from fast_domain.testing import (
    authenticated_request,
    create_test_user_with_role,
    mock_external_idp,
)

RESOURCE = "https://api.example.test/mcp"
METADATA_PATH = "/.well-known/oauth-protected-resource/mcp"
METADATA_URL = f"https://api.example.test{METADATA_PATH}"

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


def _post_mcp(client, token=None):
    headers = dict(_MCP_HEADERS)
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    return client.post("/mcp", json=_INIT_BODY, headers=headers)


def _mount_paths(app: FastAPI) -> list[str]:
    return [route.path for route in app.router.routes if isinstance(route, Mount)]


def _route_paths(app: FastAPI) -> list[str]:
    return [getattr(route, "path", None) for route in app.router.routes]


# --- external_auth unset: nothing changes -------------------------------------


def test_default_config_has_no_metadata_route_and_no_challenge(
    ai_enabled, auth_client_factory
):
    client = auth_client_factory(_build_app())
    with client:
        metadata = client.get(METADATA_PATH)
        root_metadata = client.get("/.well-known/oauth-protected-resource")
        anonymous = _post_mcp(client)
        invalid = _post_mcp(client, "not-a-real-token")

    assert metadata.status_code == 404
    assert root_metadata.status_code == 404
    assert anonymous.status_code == 401
    assert "www-authenticate" not in anonymous.headers
    assert invalid.status_code == 401
    assert "www-authenticate" not in invalid.headers


def test_default_config_rejects_a_token_that_looks_external(
    ai_enabled, auth_client_factory, idp
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, idp.mint())

    assert response.status_code == 401
    assert "www-authenticate" not in response.headers
    assert idp.fetched_urls == []


def test_external_auth_keeps_the_503_when_auth_is_disabled(
    ai_enabled, auth_client_factory, monkeypatch, external_auth
):
    client = auth_client_factory(_build_app())
    with client:
        monkeypatch.setattr(config.auth, "enable", False)
        response = _post_mcp(client)

    assert response.status_code == 503
    assert response.json() == {"detail": "Authentication is unavailable"}
    assert "www-authenticate" not in response.headers


# --- metadata endpoint --------------------------------------------------------


def test_metadata_route_returns_the_protected_resource_document(
    ai_enabled, auth_client_factory, external_auth
):
    client = auth_client_factory(_build_app())
    with client:
        response = client.get(METADATA_PATH)

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.headers["cache-control"] == "public, max-age=300"
    assert response.json() == {
        "resource": RESOURCE,
        "authorization_servers": [external_auth.issuer],
        "bearer_methods_supported": ["header"],
    }


def test_metadata_route_publishes_scopes(
    ai_enabled, auth_client_factory, external_auth
):
    external_auth.required_scopes = ["mcp:read"]
    external_auth.scopes_supported = ["mcp:read", "offline_access"]
    client = auth_client_factory(_build_app())
    with client:
        response = client.get(METADATA_PATH)

    assert response.json()["scopes_supported"] == ["mcp:read", "offline_access"]


def test_metadata_route_needs_no_authentication_and_only_serves_get(
    ai_enabled, auth_client_factory, external_auth
):
    client = auth_client_factory(_build_app())
    with client:
        anonymous = client.get(METADATA_PATH)
        post = client.post(METADATA_PATH)
        root = client.get("/.well-known/oauth-protected-resource")
        schema = client.get("/openapi.json").json()

    assert anonymous.status_code == 200
    assert post.status_code == 405
    assert root.status_code == 404
    assert METADATA_PATH not in schema["paths"]


def test_metadata_route_follows_the_resource_path(
    ai_enabled, auth_client_factory, external_auth
):
    external_auth.resource = "https://api.example.test/tools/mcp"
    client = auth_client_factory(_build_app())
    with client:
        moved = client.get("/.well-known/oauth-protected-resource/tools/mcp")
        original = client.get(METADATA_PATH)

    assert moved.status_code == 200
    assert moved.json()["resource"] == "https://api.example.test/tools/mcp"
    assert original.status_code == 404


def test_setup_registers_the_metadata_route_once(ai_enabled, external_auth):
    app = FastAPI()

    setup_ai_feature(app, config)
    setup_ai_feature(app, config)

    assert _route_paths(app).count(METADATA_PATH) == 1
    assert _mount_paths(app).count(config.ai.mount_path) == 1


def test_setup_registers_no_metadata_route_by_default(ai_enabled):
    app = FastAPI()

    setup_ai_feature(app, config)

    assert not [
        path for path in _route_paths(app) if "oauth-protected-resource" in str(path)
    ]


@pytest.mark.parametrize(
    "overrides",
    [
        {"issuer": "http://idp.example.test/"},
        {"jwks_url": ""},
        {"resource": "https://api.example.test"},
        {"allowed_subjects": []},
        {"algorithms": ["HS256"]},
    ],
)
def test_setup_rejects_an_invalid_external_auth_config(
    ai_enabled, external_auth, overrides
):
    for name, value in overrides.items():
        setattr(external_auth, name, value)
    app = FastAPI()

    with pytest.raises(RuntimeError, match="Invalid config.ai.external_auth"):
        setup_ai_feature(app, config)

    assert config.ai.mount_path not in _mount_paths(app)
    assert not [
        path for path in _route_paths(app) if "oauth-protected-resource" in str(path)
    ]


def test_setup_rejects_an_issuer_equal_to_the_fast_domain_issuer(
    ai_enabled, external_auth, monkeypatch
):
    monkeypatch.setattr(config.auth, "access_token_issuer", external_auth.issuer)

    with pytest.raises(RuntimeError, match="access_token_issuer"):
        setup_ai_feature(FastAPI(), config)


# --- guard: anonymous and fast-domain tokens ------------------------------------


def test_anonymous_request_gets_a_challenge_pointing_at_the_metadata(
    ai_enabled, auth_client_factory, external_auth
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == (
        f'Bearer resource_metadata="{METADATA_URL}"'
    )


def test_challenge_lists_the_required_scopes(
    ai_enabled, auth_client_factory, external_auth
):
    external_auth.required_scopes = ["mcp:read", "mcp:write"]
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client)

    assert response.headers["www-authenticate"] == (
        f'Bearer resource_metadata="{METADATA_URL}", scope="mcp:read mcp:write"'
    )


@pytest.mark.parametrize("token", ["not-a-real-token", "a.b.c"])
def test_unparseable_bearer_goes_to_the_fast_domain_path(
    ai_enabled, auth_client_factory, external_auth, idp, token
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, token)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == (
        f'Bearer resource_metadata="{METADATA_URL}"'
    )
    assert idp.fetched_urls == []


def test_token_from_another_issuer_goes_to_the_fast_domain_path(
    ai_enabled, auth_client_factory, external_auth, idp
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, idp.mint(iss="https://other.example.test/"))

    assert response.status_code == 401
    assert "error=" not in response.headers["www-authenticate"]
    assert idp.fetched_urls == []


def test_fast_domain_admin_token_is_still_accepted(
    ai_enabled, auth_client_factory, external_auth, idp
):
    client = auth_client_factory(_build_app())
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
    assert idp.fetched_urls == []


def test_fast_domain_non_admin_token_is_forbidden_without_a_challenge(
    ai_enabled, auth_client_factory, external_auth
):
    client = auth_client_factory(_build_app())
    with client:
        user_auth = create_test_user_with_role(
            client, email="mcp-user@example.com", role="user"
        )
        response = authenticated_request(
            client, "POST", "/mcp", user_auth["access_token"],
            json=_INIT_BODY, headers=dict(_MCP_HEADERS),
        )

    assert response.status_code == 403
    assert "www-authenticate" not in response.headers


# --- guard: external tokens ---------------------------------------------------


def test_valid_allowlisted_external_token_is_accepted(
    ai_enabled, auth_client_factory, external_auth, idp
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, idp.mint())

    assert response.status_code == 200
    assert response.json()["result"]["serverInfo"]["name"] == "fast-domain-ai"
    assert idp.fetched_urls == [idp.jwks_url]


def test_valid_token_with_the_required_scope_is_accepted(
    ai_enabled, auth_client_factory, external_auth, idp
):
    external_auth.required_scopes = ["mcp:read"]
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, idp.mint(scope="openid mcp:read"))

    assert response.status_code == 200


def test_subject_outside_the_allowlist_is_forbidden_without_a_challenge(
    ai_enabled, auth_client_factory, external_auth, idp
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, idp.mint(sub="idp|someone-else"))

    assert response.status_code == 403
    assert response.json() == {"detail": "Subject is not allowed"}
    assert "www-authenticate" not in response.headers


def test_wrong_audience_is_an_invalid_token(
    ai_enabled, auth_client_factory, external_auth, idp
):
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, idp.mint(aud="https://api.example.test/other"))

    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid access token"}
    assert response.headers["www-authenticate"] == (
        f'Bearer error="invalid_token", resource_metadata="{METADATA_URL}"'
    )


def test_forged_signature_is_an_invalid_token_and_never_tried_as_fast_domain(
    ai_enabled, auth_client_factory, external_auth, idp
):
    from cryptography.hazmat.primitives.asymmetric import rsa

    forged = idp.mint(key=rsa.generate_private_key(public_exponent=65537, key_size=2048))
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, forged)

    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith(
        'Bearer error="invalid_token"'
    )


def test_expired_external_token_is_an_invalid_token(
    ai_enabled, auth_client_factory, external_auth, idp
):
    import time

    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, idp.mint(exp=int(time.time()) - 3600))

    assert response.status_code == 401
    assert 'error="invalid_token"' in response.headers["www-authenticate"]


def test_missing_required_scope_is_forbidden_with_an_insufficient_scope_challenge(
    ai_enabled, auth_client_factory, external_auth, idp
):
    external_auth.required_scopes = ["mcp:read"]
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, idp.mint(scope="openid"))

    assert response.status_code == 403
    assert response.json() == {"detail": "Insufficient scope"}
    assert response.headers["www-authenticate"] == (
        'Bearer error="insufficient_scope", scope="mcp:read", '
        f'resource_metadata="{METADATA_URL}"'
    )


def test_jwks_unavailable_is_a_503_without_a_challenge(
    ai_enabled, auth_client_factory, external_auth, idp
):
    idp.fetch_error = httpx.ConnectError("idp down")
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, idp.mint())

    assert response.status_code == 503
    assert response.json() == {"detail": "Token verification is unavailable"}
    assert "www-authenticate" not in response.headers


def test_jwks_outage_answers_fast_with_one_fetch_per_cooldown(
    ai_enabled, auth_client_factory, external_auth, idp
):
    idp.fetch_error = httpx.ConnectError("idp down")
    client = auth_client_factory(_build_app())
    with client:
        responses = [_post_mcp(client, idp.mint()) for _ in range(2)]

    for response in responses:
        assert response.status_code == 503
        assert response.json() == {"detail": "Token verification is unavailable"}
        assert "www-authenticate" not in response.headers
    assert len(idp.fetched_urls) == 1


def test_error_bodies_never_echo_token_content(
    ai_enabled, auth_client_factory, external_auth, idp
):
    token = idp.mint(aud="https://api.example.test/other")
    client = auth_client_factory(_build_app())
    with client:
        response = _post_mcp(client, token)

    assert token not in response.text
    assert idp.subject not in response.text
    assert "aud" not in response.text


# --- external tokens are accepted by the MCP guard only -----------------------------


def test_external_token_is_rejected_by_rest_routes(
    ai_enabled, auth_client_factory, external_auth, idp
):
    client = auth_client_factory(_build_app())
    with client:
        response = client.get(
            "/auth/me", headers={"Authorization": f"Bearer {idp.mint()}"}
        )

    assert response.status_code == 401


def test_external_token_is_accepted_when_fast_domain_bearer_is_disabled(
    ai_enabled, auth_client_factory, external_auth, idp, monkeypatch
):
    client = auth_client_factory(_build_app())
    with client:
        admin_auth = create_test_user_with_role(
            client, email="mcp-bearer-off@example.com", role="admin"
        )
        # The login response set a cookie; only the bearer transport is under test.
        client.cookies.clear()
        monkeypatch.setattr(config.auth, "enable_bearer", False)

        external = _post_mcp(client, idp.mint())
        fast_domain = _post_mcp(client, admin_auth["access_token"])

    assert external.status_code == 200
    assert fast_domain.status_code == 401

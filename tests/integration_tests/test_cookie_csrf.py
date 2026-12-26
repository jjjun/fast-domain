"""Integration coverage for cookie-authenticated CSRF protection."""

from __future__ import annotations

import base64

import pytest
from fastapi import APIRouter, Depends

from fast_domain.auth.backend import current_active_user
from fast_domain.auth.csrf import CSRF_HEADER_NAME, issue_csrf_token
from fast_domain.auth.models import User
from fast_domain.testing import authenticated_request, create_test_user_with_role


@pytest.fixture(scope="module")
def csrf_test_app():
    from fast_domain import configure_middleware
    from fast_domain.config import config
    from tests.support.auth import build_auth_app

    original_cors_allow_origins = config.cors_allow_origins
    config.cors_allow_origins = ["https://app.example.test"]

    try:
        router = APIRouter()

        @router.post("/mutate")
        async def mutate(_: User = Depends(current_active_user)):
            return {"ok": True}

        return build_auth_app(
            auth_config={
                "allow_user_registration": True,
                "csrf_trusted_origins": ["https://app.example.test"],
            },
            extra_routers=[router],
            middleware=configure_middleware,
        )
    finally:
        config.cors_allow_origins = original_cors_allow_origins


def _csrf_client(auth_client_factory, monkeypatch, csrf_test_app):
    from fast_domain.config import config

    monkeypatch.setattr(config.auth, "csrf_trusted_origins", ["https://app.example.test"])
    monkeypatch.setattr(config, "cors_allow_origins", ["https://app.example.test"])
    return auth_client_factory(
        csrf_test_app,
        auth_config={"allow_user_registration": True},
    )


def test_cross_origin_cookie_mutation_exposes_csrf_token(
    auth_client_factory, monkeypatch, csrf_test_app
):
    client = _csrf_client(auth_client_factory, monkeypatch, csrf_test_app)
    auth_data = create_test_user_with_role(client, email="csrf-cors@example.com", role="admin")

    response = client.post(
        "/mutate",
        headers={
            "Origin": "https://app.example.test",
            CSRF_HEADER_NAME: auth_data["csrf_token"],
        },
    )

    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == "https://app.example.test"
    assert response.headers["Access-Control-Allow-Credentials"] == "true"
    exposed_headers = response.headers["Access-Control-Expose-Headers"]
    assert CSRF_HEADER_NAME.lower() in exposed_headers.lower().split(", ")
    assert response.headers[CSRF_HEADER_NAME] != auth_data["csrf_token"]


def test_cross_origin_csrf_rejection_includes_cors_headers(
    auth_client_factory, monkeypatch, csrf_test_app
):
    client = _csrf_client(auth_client_factory, monkeypatch, csrf_test_app)
    create_test_user_with_role(client, email="csrf-cors-rejected@example.com", role="admin")

    response = client.post("/mutate", headers={"Origin": "https://app.example.test"})

    assert response.status_code == 403
    assert response.headers["Access-Control-Allow-Origin"] == "https://app.example.test"


def test_cookie_mutation_requires_trusted_origin_and_token(
    auth_client_factory, monkeypatch, csrf_test_app
):
    client = _csrf_client(auth_client_factory, monkeypatch, csrf_test_app)
    auth_data = create_test_user_with_role(client, email="csrf-admin@example.com", role="admin")

    missing_token = client.post("/mutate", headers={"Origin": "https://app.example.test"})
    assert missing_token.status_code == 403

    invalid_token = client.post(
        "/mutate",
        headers={"Origin": "https://app.example.test", CSRF_HEADER_NAME: "invalid"},
    )
    assert invalid_token.status_code == 403

    sibling_origin = client.post(
        "/mutate",
        headers={
            "Origin": "https://admin.example.test",
            CSRF_HEADER_NAME: auth_data["csrf_token"],
        },
    )
    assert sibling_origin.status_code == 403

    allowed = client.post(
        "/mutate",
        headers={
            "Origin": "https://app.example.test",
            CSRF_HEADER_NAME: auth_data["csrf_token"],
        },
    )
    assert allowed.status_code == 200
    assert allowed.headers[CSRF_HEADER_NAME] != auth_data["csrf_token"]
    rotated = client.post(
        "/mutate",
        headers={
            "Origin": "https://app.example.test",
            CSRF_HEADER_NAME: allowed.headers[CSRF_HEADER_NAME],
        },
    )
    assert rotated.status_code == 200


def test_cookie_logout_requires_csrf_token(
    auth_client_factory, monkeypatch, csrf_test_app
):
    client = _csrf_client(auth_client_factory, monkeypatch, csrf_test_app)
    auth_data = create_test_user_with_role(client, email="csrf-logout@example.com", role="admin")

    assert client.post("/auth/logout", headers={"Origin": "https://app.example.test"}).status_code == 403
    response = client.post(
        "/auth/logout",
        headers={
            "Origin": "https://app.example.test",
            CSRF_HEADER_NAME: auth_data["csrf_token"],
        },
    )
    assert response.status_code == 200
    assert CSRF_HEADER_NAME not in response.headers


def test_cookie_logout_all_requires_csrf_and_does_not_reissue_csrf_cookie(
    auth_client_factory,
    monkeypatch,
    csrf_test_app,
):
    client = _csrf_client(auth_client_factory, monkeypatch, csrf_test_app)
    auth_data = create_test_user_with_role(
        client,
        email="csrf-logout-all@example.com",
        role="admin",
    )

    missing_token = client.post(
        "/auth/logout-all",
        headers={"Origin": "https://app.example.test"},
    )
    assert missing_token.status_code == 403

    response = client.post(
        "/auth/logout-all",
        headers={
            "Origin": "https://app.example.test",
            CSRF_HEADER_NAME: auth_data["csrf_token"],
        },
    )

    assert response.status_code == 200
    assert CSRF_HEADER_NAME not in response.headers
    assert client.cookies.get("csrf_token") is None


def test_cookie_csrf_tokens_expire_and_cannot_be_replayed(
    auth_client_factory, monkeypatch, csrf_test_app
):
    client = _csrf_client(auth_client_factory, monkeypatch, csrf_test_app)
    auth_data = create_test_user_with_role(client, email="csrf-replay@example.com", role="admin")
    headers = {
        "Origin": "https://app.example.test",
        CSRF_HEADER_NAME: auth_data["csrf_token"],
    }

    assert client.post("/mutate", headers=headers).status_code == 200
    assert client.post("/mutate", headers=headers).status_code == 403

    from fast_domain.auth import csrf

    monkeypatch.setattr(csrf.time, "time", lambda: 1_000)
    expired_token = issue_csrf_token(client.cookies.get("access_token"))
    client.cookies.set("csrf_token", expired_token)
    monkeypatch.setattr(csrf.time, "time", lambda: 2_000)
    expired = client.post(
        "/mutate",
        headers={"Origin": "https://app.example.test", CSRF_HEADER_NAME: expired_token},
    )
    assert expired.status_code == 403


def test_bearer_requests_do_not_require_csrf_token(
    auth_client_factory, monkeypatch, csrf_test_app
):
    client = _csrf_client(auth_client_factory, monkeypatch, csrf_test_app)
    auth_data = create_test_user_with_role(client, email="csrf-bearer@example.com", role="admin")

    # A genuine bearer-only client never holds the auth cookie; drop it here
    # so this exercises the intended exemption instead of the mixed
    # cookie+bearer case covered below.
    client.cookies.clear()
    response = authenticated_request(client, "POST", "/mutate", auth_data["access_token"])
    assert response.status_code == 200


def test_invalid_bearer_token_does_not_bypass_csrf_when_cookie_present(
    auth_client_factory, monkeypatch, csrf_test_app
):
    client = _csrf_client(auth_client_factory, monkeypatch, csrf_test_app)
    create_test_user_with_role(client, email="csrf-junk-bearer@example.com", role="admin")

    junk_bearer = {"Authorization": "Bearer junk"}
    with_origin = client.post(
        "/mutate",
        headers={**junk_bearer, "Origin": "https://app.example.test"},
    )
    assert with_origin.status_code == 403

    without_origin = client.post("/mutate", headers=junk_bearer)
    assert without_origin.status_code == 403


def test_valid_bearer_token_with_cookie_still_requires_csrf_token(
    auth_client_factory, monkeypatch, csrf_test_app
):
    client = _csrf_client(auth_client_factory, monkeypatch, csrf_test_app)
    auth_data = create_test_user_with_role(client, email="csrf-valid-bearer@example.com", role="admin")

    bearer_headers = {
        "Authorization": f"Bearer {auth_data['access_token']}",
        "Origin": "https://app.example.test",
    }
    missing_token = client.post("/mutate", headers=bearer_headers)
    assert missing_token.status_code == 403

    with_token = client.post(
        "/mutate",
        headers={**bearer_headers, CSRF_HEADER_NAME: auth_data["csrf_token"]},
    )
    assert with_token.status_code == 200


def test_csrf_still_enforced_when_bearer_disabled(
    auth_client_factory, monkeypatch, csrf_test_app
):
    client = _csrf_client(auth_client_factory, monkeypatch, csrf_test_app)
    from fast_domain.config import config

    create_test_user_with_role(client, email="csrf-no-bearer@example.com", role="admin")
    monkeypatch.setattr(config.auth, "enable_bearer", False)

    response = client.post(
        "/mutate",
        headers={"Authorization": "Bearer junk", "Origin": "https://app.example.test"},
    )
    assert response.status_code == 403


def test_safe_requests_do_not_consume_csrf_tokens(
    auth_client_factory, monkeypatch, csrf_test_app
):
    client = _csrf_client(auth_client_factory, monkeypatch, csrf_test_app)
    auth_data = create_test_user_with_role(client, email="csrf-safe@example.com", role="admin")

    assert client.get("/auth/me").status_code == 200
    response = client.post(
        "/mutate",
        headers={
            "Origin": "https://app.example.test",
            CSRF_HEADER_NAME: auth_data["csrf_token"],
        },
    )
    assert response.status_code == 200


def test_proxy_derived_same_origin_is_allowed(
    auth_client_factory, monkeypatch, csrf_test_app
):
    client = _csrf_client(auth_client_factory, monkeypatch, csrf_test_app)
    from fast_domain.config import config

    monkeypatch.setattr(config.auth, "csrf_trusted_origins", [])
    monkeypatch.setattr(config.auth, "csrf_trust_forwarded_origin", True)
    auth_data = create_test_user_with_role(client, email="csrf-proxy@example.com", role="admin")

    response = client.post(
        "/mutate",
        headers={
            "Origin": "https://api.example.test",
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "api.example.test",
            CSRF_HEADER_NAME: auth_data["csrf_token"],
        },
    )
    assert response.status_code == 200


def _deeply_nested_json_token(_token: str) -> str:
    # Well-formed base64url whose JSON nests deeper than the parser allows.
    payload = base64.urlsafe_b64encode(b"[" * 100_000).rstrip(b"=").decode("ascii")
    return f"{payload}.AAAA"


@pytest.mark.parametrize(
    "malform",
    [
        pytest.param(lambda token: token[:-40] + "!!" + token[-40:], id="junk-in-signature"),
        pytest.param(lambda token: token + "==", id="excess-padding"),
        pytest.param(lambda token: token[:5] + " " + token[5:], id="space-in-payload"),
        pytest.param(lambda token: token + "\u00e9", id="non-ascii-suffix"),
        pytest.param(lambda token: "\u00e9.\u00e9", id="non-ascii-only"),
        pytest.param(_deeply_nested_json_token, id="deeply-nested-json"),
    ],
)
def test_malformed_csrf_token_is_rejected_with_403(
    auth_client_factory, monkeypatch, csrf_test_app, malform
):
    client = _csrf_client(auth_client_factory, monkeypatch, csrf_test_app)
    auth_data = create_test_user_with_role(client, email="csrf-malformed@example.com", role="admin")
    malformed = malform(auth_data["csrf_token"]).encode("latin-1")
    auth_cookie = client.cookies.get("access_token").encode("ascii")

    # The same malformed value is sent as the header and as the double-submit
    # cookie, so the request reaches the token's signature check. The raw
    # Cookie header replaces the client's cookie jar for this request.
    response = client.post(
        "/mutate",
        headers={
            "Origin": "https://app.example.test",
            CSRF_HEADER_NAME: malformed,
            "Cookie": b"access_token=" + auth_cookie + b"; csrf_token=" + malformed,
        },
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "CSRF token validation failed"}
    assert CSRF_HEADER_NAME not in response.headers

    # A rejected request does not consume the token that was issued.
    accepted = client.post(
        "/mutate",
        headers={
            "Origin": "https://app.example.test",
            CSRF_HEADER_NAME: auth_data["csrf_token"],
        },
    )
    assert accepted.status_code == 200


def test_non_ascii_csrf_cookie_is_rejected_with_403(
    auth_client_factory, monkeypatch, csrf_test_app
):
    client = _csrf_client(auth_client_factory, monkeypatch, csrf_test_app)
    auth_data = create_test_user_with_role(client, email="csrf-cookie-bytes@example.com", role="admin")
    auth_cookie = client.cookies.get("access_token").encode("ascii")

    response = client.post(
        "/mutate",
        headers={
            "Origin": "https://app.example.test",
            CSRF_HEADER_NAME: auth_data["csrf_token"],
            "Cookie": b"access_token=" + auth_cookie + b"; csrf_token=\xe9",
        },
    )

    assert response.status_code == 403
    assert response.json() == {"detail": "CSRF token validation failed"}

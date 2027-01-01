"""The auth routes of an app from ``create_app()`` cap the body they read."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest
from fastapi.routing import APIRoute
from pydantic import BaseModel

from fast_domain.auth.csrf import CSRF_HEADER_NAME
from fast_domain.auth.schemas import (
    AdminUserCreate,
    AdminUserUpdate,
    CapabilityValueUpdate,
    GoogleAuthCodeRequest,
    GoogleIDTokenRequest,
    ProfileUpdateRequest,
    PublicUserCreate,
)
from fast_domain.testing import (
    authenticated_request,
    create_test_user_with_role,
    default_google_profile,
)
from tests.support.asgi import run_asgi_request

AUTH_BODY_CAP = 64 * 1024
CHUNK = 4 * 1024
TRUSTED_ORIGIN = "https://app.example.test"

JSON_ROUTES = [
    ("POST", "/auth/register"),
    ("PATCH", "/auth/profile"),
    ("POST", "/auth/google/id-token"),
    ("POST", "/auth/google/id-token/code"),
    ("POST", "/auth/admin/users"),
    ("PATCH", "/auth/admin/users/1"),
    ("PUT", "/auth/admin/users/1/capabilities/beta"),
]
FORM_ROUTES = [("POST", "/auth/login")]


def _padded(prefix: bytes, suffix: bytes, size: int) -> bytes:
    return prefix + b"x" * (size - len(prefix) - len(suffix)) + suffix


def _oversized_bodies() -> dict[str, tuple[bytes, bytes]]:
    """One body per content type, as (content type, body), twice the auth cap."""
    size = 2 * AUTH_BODY_CAP
    return {
        "json": (b"application/json", _padded(b'{"email":"', b'"}', size)),
        "urlencoded": (
            b"application/x-www-form-urlencoded",
            _padded(b"username=", b"", size),
        ),
        "multipart": (
            b"multipart/form-data; boundary=auth-boundary",
            _padded(
                b'--auth-boundary\r\nContent-Disposition: form-data; name="username"'
                b"\r\n\r\n",
                b"\r\n--auth-boundary--\r\n",
                size,
            ),
        ),
    }


@pytest.fixture
def auth_settings(monkeypatch):
    """Enable every optional auth route that reads a body."""
    from fast_domain.config import config

    monkeypatch.setattr(
        config,
        "auth",
        replace(
            config.auth,
            enable=True,
            enable_cookie=False,
            allow_user_registration=True,
            csrf_trusted_origins=[TRUSTED_ORIGIN],
            google_client_id="google-client-id",
            google_client_secret="google-client-secret",
            google_allowed_redirect_uris=["https://app.example.test/callback"],
        ),
    )
    config.auth.google_signup_profiles = [default_google_profile()]
    return config


def _build_app():
    from fast_domain import create_app
    from fast_domain.auth.api.routes import create_auth_router

    return create_app(routers=[create_auth_router()])


@pytest.mark.parametrize("content_type", ["json", "urlencoded", "multipart"])
@pytest.mark.parametrize("method, path", JSON_ROUTES + FORM_ROUTES)
def test_auth_route_rejects_a_declared_body_over_its_cap(
    auth_settings, method, path, content_type
):
    header, body = _oversized_bodies()[content_type]

    status, response_body, received_bytes = run_asgi_request(
        _build_app(),
        method=method,
        path=path,
        body=body,
        headers=[
            (b"content-type", header),
            (b"content-length", str(len(body)).encode("ascii")),
        ],
        chunk_size=CHUNK,
    )

    assert (status, response_body) == (413, b"Request body too large")
    assert received_bytes == 0


@pytest.mark.parametrize(
    "method, path, content_type",
    [
        (*route, content_type)
        for route in JSON_ROUTES
        for content_type in ("json", "urlencoded", "multipart")
    ]
    # A form route does not read a JSON body at all.
    + [
        (*route, content_type)
        for route in FORM_ROUTES
        for content_type in ("urlencoded", "multipart")
    ],
)
def test_auth_route_stops_reading_a_chunked_body_at_its_cap(
    auth_settings, method, path, content_type
):
    header, body = _oversized_bodies()[content_type]

    status, response_body, received_bytes = run_asgi_request(
        _build_app(),
        method=method,
        path=path,
        body=body,
        headers=[(b"content-type", header), (b"transfer-encoding", b"chunked")],
        chunk_size=CHUNK,
    )

    assert (status, response_body) == (413, b"Request body too large")
    assert received_bytes == AUTH_BODY_CAP + CHUNK


def _auth_body_caps(app) -> dict[tuple[str, str], int | None]:
    return {
        (method, route.path): getattr(route, "max_body_bytes", None)
        for route in app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/auth/")
        if route.body_field is not None
        for method in route.methods
    }


def test_every_auth_route_with_a_body_has_the_cap(auth_settings):
    caps = _auth_body_caps(_build_app())

    assert set(caps) == {
        (method, path.replace("/users/1", "/users/{user_id}").replace("/beta", "/{name}"))
        for method, path in JSON_ROUTES + FORM_ROUTES
    }
    assert set(caps.values()) == {AUTH_BODY_CAP}


@pytest.mark.parametrize("overall, expected", [(1024, 1024), (0, AUTH_BODY_CAP)])
def test_auth_cap_does_not_exceed_the_overall_cap(
    auth_settings, monkeypatch, overall, expected
):
    monkeypatch.setattr(auth_settings.files, "max_request_body_bytes", overall)

    assert set(_auth_body_caps(_build_app()).values()) == {expected}


def test_auth_cap_follows_an_overall_cap_lowered_after_the_router_was_built(
    auth_settings, monkeypatch
):
    from fast_domain import create_app
    from fast_domain.auth.api.routes import create_auth_router

    router = create_auth_router()
    monkeypatch.setattr(auth_settings.files, "max_request_body_bytes", 64)

    assert set(_auth_body_caps(create_app(routers=[router])).values()) == {64}


# --- Requests within the cap ---------------------------------------------------------


def _largest_value(field) -> str:
    """Return a value for ``field`` whose JSON form is as long as the field allows.

    ``json.dumps`` writes a character outside the BMP as two ``\\uXXXX`` escapes,
    12 bytes, and no character takes more.
    """
    limits = [
        item.max_length for item in field.metadata if hasattr(item, "max_length")
    ]
    # The fields without a limit are passwords and Google credentials.
    return "\U0001f600" * (limits[0] if limits else 512)


@pytest.mark.parametrize(
    "schema",
    [
        PublicUserCreate,
        AdminUserCreate,
        AdminUserUpdate,
        ProfileUpdateRequest,
        CapabilityValueUpdate,
        GoogleIDTokenRequest,
        GoogleAuthCodeRequest,
    ],
)
def test_the_largest_valid_json_body_fits_the_auth_cap(schema: type[BaseModel]):
    payload = {}
    for name, field in schema.model_fields.items():
        if name == "email":
            # The address itself ends at 254 characters, but the "Name <address>"
            # form is accepted up to 2048.
            address = " <user@example.com>"
            payload[name] = '"' + "\U0001f600" * (2046 - len(address)) + '"' + address
            assert len(payload[name]) == 2048
        elif bool in (field.annotation, *getattr(field.annotation, "__args__", ())):
            payload[name] = False
        else:
            payload[name] = _largest_value(field)

    body = json.dumps(payload)

    schema.model_validate_json(body)
    assert len(body) <= AUTH_BODY_CAP


def test_registration_login_and_profile_update_still_work(
    auth_settings, auth_client_factory
):
    client = auth_client_factory(_build_app())

    registered = client.post(
        "/auth/register",
        json={
            "email": "body-cap@example.com",
            "password": "testpass123",
            "display_name": "Body Cap",
        },
    )
    assert registered.status_code == 201

    credentials = {"username": "body-cap@example.com", "password": "testpass123"}
    multipart_login = client.post(
        "/auth/login", files={name: (None, value) for name, value in credentials.items()}
    )
    assert multipart_login.status_code == 200
    login = client.post("/auth/login", data=credentials)
    assert login.status_code == 200

    bio = "\U0001f600" * 1000
    updated = authenticated_request(
        client,
        "PATCH",
        "/auth/profile",
        login.json()["access_token"],
        content=json.dumps({"bio": bio}),
        headers={"content-type": "application/json"},
    )
    assert updated.status_code == 200
    assert updated.json()["bio"] == bio


@pytest.mark.parametrize("declared", [True, False], ids=["declared", "chunked"])
@pytest.mark.parametrize(
    "method, path, cap",
    [("PATCH", "/auth/profile", AUTH_BODY_CAP), ("POST", "/mutate", 2 * 1024 * 1024)],
    ids=["route-cap", "json-cap"],
)
def test_body_caps_work_behind_the_csrf_middleware_with_a_cookie(
    auth_settings, auth_client_factory, method, path, cap, declared
):
    from fastapi import APIRouter

    from fast_domain import create_app
    from fast_domain.auth.api.routes import create_auth_router

    auth_settings.auth.enable_cookie = True
    router = APIRouter()

    @router.post("/mutate")
    async def mutate(payload: dict):
        return {"ok": True}

    client = auth_client_factory(create_app(routers=[create_auth_router(), router]))
    user = create_test_user_with_role(client, email="csrf-body-cap@example.com")
    cookies = "; ".join(f"{name}={value}" for name, value in client.cookies.items())
    chunk = 64 * 1024

    def send(body: bytes):
        return run_asgi_request(
            client.app,
            method=method,
            path=path,
            body=body,
            headers=[
                (b"host", b"testserver"),
                (b"origin", TRUSTED_ORIGIN.encode("ascii")),
                (b"cookie", cookies.encode("latin-1")),
                (CSRF_HEADER_NAME.lower().encode("ascii"), user["csrf_token"].encode()),
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii"))
                if declared
                else (b"transfer-encoding", b"chunked"),
            ],
            chunk_size=chunk,
        )

    status, response_body, received_bytes = send(
        _padded(b'{"value":"', b'"}', cap + 4 * chunk)
    )

    assert (status, response_body) == (413, b"Request body too large")
    assert received_bytes == (0 if declared else cap + chunk)


def test_csrf_rejection_does_not_depend_on_the_body_size(
    auth_settings, auth_client_factory
):
    """A request the CSRF middleware refuses never reaches the body caps."""
    auth_settings.auth.enable_cookie = True
    client = auth_client_factory(_build_app())
    create_test_user_with_role(client, email="csrf-refused@example.com")

    response = client.patch(
        "/auth/profile",
        content=b"x" * (2 * AUTH_BODY_CAP),
        headers={"content-type": "application/json", "origin": TRUSTED_ORIGIN},
    )

    assert response.status_code == 403

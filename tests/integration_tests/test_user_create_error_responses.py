"""Error responses of ``POST /auth/register`` and ``POST /auth/admin/users``.

Both routes answer a rejected user creation with ``400``. They share every
``detail`` except the one for an existing account.
"""

from __future__ import annotations

import pytest
from fastapi_users.exceptions import InvalidPasswordException, UserAlreadyExists
from sqlalchemy.exc import IntegrityError

from fast_domain.auth.config import AuthProductionConfigError
from fast_domain.auth.manager import TenantScopedUserDatabase, UserManager
from fast_domain.testing import authenticated_request
from tests.support.auth import raise_integrity_error

DUPLICATE_DETAIL = {
    "register": "REGISTER_USER_ALREADY_EXISTS",
    "admin": "USER_ALREADY_EXISTS",
}


def _create_user(client, route: str, admin_token: str, **overrides):
    """Send a valid create request to the register or the admin route."""
    if route == "register":
        payload = {
            "email": "create-error@example.com",
            "password": "password123",
            "display_name": "Create Error",
            **overrides,
        }
        return client.post("/auth/register", json=payload)
    payload = {
        "email": "create-error@example.com",
        "password": "password123",
        "display_name": "Create Error",
        "role": "editor",
        "tenant": "default",
        **overrides,
    }
    return authenticated_request(
        client, "POST", "/auth/admin/users", admin_token, json=payload
    )


def _assert_bad_request(response, detail: str) -> None:
    assert response.status_code == 400
    assert response.json() == {"detail": detail}
    assert response.headers.get_list("set-cookie") == []


@pytest.mark.parametrize("route", ["register", "admin"])
async def test_existing_email_is_rejected_with_the_route_detail(
    shared_auth_api_client, admin_user, admin_token, test_user, route
):
    response = _create_user(
        shared_auth_api_client, route, admin_token, email=test_user.email
    )

    _assert_bad_request(response, DUPLICATE_DETAIL[route])


@pytest.mark.parametrize("route", ["register", "admin"])
async def test_existing_email_reported_by_the_manager_is_rejected_with_the_route_detail(
    shared_auth_api_client, admin_user, admin_token, monkeypatch, route
):
    async def already_exists(self, user_create, safe, request):
        raise UserAlreadyExists()

    monkeypatch.setattr(UserManager, "_create_hashing_off_loop", already_exists)

    response = _create_user(shared_auth_api_client, route, admin_token)

    _assert_bad_request(response, DUPLICATE_DETAIL[route])


@pytest.mark.parametrize("route", ["register", "admin"])
async def test_unique_violation_on_insert_is_rejected_with_the_route_detail(
    shared_auth_api_client, admin_user, admin_token, monkeypatch, route
):
    async def fail_create(self, create_dict):
        raise_integrity_error("UNIQUE constraint failed: auth_users.email")

    monkeypatch.setattr(TenantScopedUserDatabase, "create", fail_create)

    response = _create_user(shared_auth_api_client, route, admin_token)

    _assert_bad_request(response, DUPLICATE_DETAIL[route])


@pytest.mark.parametrize("route", ["register", "admin"])
async def test_other_integrity_error_on_insert_is_not_turned_into_a_response(
    shared_auth_api_client, admin_user, admin_token, monkeypatch, route
):
    raised = []

    async def fail_create(self, create_dict):
        try:
            raise_integrity_error("NOT NULL constraint failed: auth_users.token_version")
        except IntegrityError as exc:
            raised.append(exc)
            raise

    monkeypatch.setattr(TenantScopedUserDatabase, "create", fail_create)

    with pytest.raises(IntegrityError) as exc_info:
        _create_user(shared_auth_api_client, route, admin_token)

    # The original database error leaves the route unchanged.
    assert exc_info.value is raised[0]


@pytest.mark.parametrize("route", ["register", "admin"])
@pytest.mark.parametrize(
    ("reason", "detail"),
    [
        ("Password is too common.", "Password is too common."),
        ("", "Invalid password"),
        (None, "Invalid password"),
    ],
    ids=["with-reason", "empty-reason", "no-reason"],
)
async def test_password_rejected_by_the_manager_returns_its_reason(
    shared_auth_api_client, admin_user, admin_token, monkeypatch, route, reason, detail
):
    async def reject_password(self, password, user):
        raise InvalidPasswordException(reason=reason)

    monkeypatch.setattr(UserManager, "validate_password", reject_password)

    response = _create_user(shared_auth_api_client, route, admin_token)

    _assert_bad_request(response, detail)


@pytest.mark.parametrize("route", ["register", "admin"])
async def test_unsafe_password_configuration_error_returns_its_message(
    shared_auth_api_client, admin_user, admin_token, monkeypatch, route
):
    def reject_password(password, role, auth_config, exec_env):
        raise AuthProductionConfigError("password is not allowed for this role")

    monkeypatch.setattr(
        "fast_domain.auth.manager.validate_password_for_role", reject_password
    )

    response = _create_user(shared_auth_api_client, route, admin_token)

    _assert_bad_request(response, "password is not allowed for this role")


async def test_admin_create_rejects_the_default_admin_password_for_an_admin(
    shared_auth_api_client, admin_user, admin_token
):
    response = _create_user(
        shared_auth_api_client,
        "admin",
        admin_token,
        role="admin",
        password="admin123",
    )

    _assert_bad_request(
        response,
        "The default admin password is not allowed. "
        "Set config.auth.default_admin_password to a project-specific strong password.",
    )


@pytest.mark.parametrize("route", ["register", "admin"])
async def test_display_name_with_a_control_character_returns_the_validation_message(
    shared_auth_api_client, admin_user, admin_token, route
):
    response = _create_user(
        shared_auth_api_client, route, admin_token, display_name="Create\x00Error"
    )

    _assert_bad_request(response, "display_name must not contain control characters")


@pytest.mark.parametrize("route", ["register", "admin"])
async def test_blank_display_name_returns_the_validation_message(
    shared_auth_api_client, admin_user, admin_token, route
):
    response = _create_user(
        shared_auth_api_client, route, admin_token, display_name="   "
    )

    _assert_bad_request(response, "display_name must not be blank")


@pytest.mark.parametrize(
    ("field", "value", "detail"),
    [
        ("tenant", "   ", "tenant must not be blank"),
        (
            "tenant",
            "acme\u200b",
            "tenant must not contain control or zero-width characters",
        ),
        ("role", "   ", "role must not be blank"),
        (
            "role",
            "editor\x00",
            "role must not contain control or zero-width characters",
        ),
    ],
    ids=["blank-tenant", "zero-width-tenant", "blank-role", "control-character-role"],
)
async def test_admin_create_rejects_an_invalid_tenant_or_role_before_creating(
    shared_auth_api_client, admin_user, admin_token, monkeypatch, field, value, detail
):
    created = []

    async def record_create(self, user_create, safe=False, request=None):
        created.append(user_create)

    monkeypatch.setattr(UserManager, "create", record_create)

    response = _create_user(
        shared_auth_api_client, "admin", admin_token, **{field: value}
    )

    _assert_bad_request(response, detail)
    assert created == []


@pytest.mark.parametrize("route", ["register", "admin"])
async def test_tenant_mismatch_reported_by_the_manager_returns_its_code(
    shared_auth_api_client, admin_user, admin_token, monkeypatch, route
):
    async def mismatch(self, create_dict):
        raise ValueError("CREATE_TENANT_MISMATCH")

    monkeypatch.setattr(TenantScopedUserDatabase, "create", mismatch)

    response = _create_user(shared_auth_api_client, route, admin_token)

    _assert_bad_request(response, "CREATE_TENANT_MISMATCH")


@pytest.mark.parametrize("route", ["register", "admin"])
async def test_successful_create_returns_the_managed_user(
    shared_auth_api_client, admin_user, admin_token, route
):
    response = _create_user(shared_auth_api_client, route, admin_token)

    assert response.status_code == 201
    data = response.json()
    assert set(data) == {
        "id",
        "email",
        "display_name",
        "avatar_url",
        "bio",
        "tenant",
        "role",
        "is_active",
    }
    assert data["email"] == "create-error@example.com"
    assert data["tenant"] == "default"
    assert data["role"] == ("user" if route == "register" else "editor")
    assert data["is_active"] is True

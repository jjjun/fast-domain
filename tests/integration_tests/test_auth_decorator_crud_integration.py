"""Integration tests for auth decorators combined with CRUD decorators."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from fast_domain.auth.decorators import require_auth, require_role
from fast_domain.auth.models import User as AuthUser
from fast_domain.decorators import list_endpoint
from fast_domain.dependencies import pagination_params
from fast_domain.testing import authenticated_request
from repom.database import get_db_session
from repom.repositories.base_repository import BaseRepository
from tests.fixtures.test_models.user import User as SampleUser


class ProtectedUserFilterParams(BaseModel):
    name: str | None = None
    email: str | None = None


class ProtectedUserRepository(BaseRepository[SampleUser]):
    pass


def _order_params() -> dict[str, str | None]:
    return {"order_by": None}


def _build_router() -> APIRouter:
    router = APIRouter(prefix="/protected", tags=["protected"])

    @router.get("/users")
    @require_auth()
    @list_endpoint(ProtectedUserRepository, include_count=True)
    def list_users(
        pagination: dict = Depends(pagination_params),
        order_params: dict = Depends(_order_params),
        filter_params: ProtectedUserFilterParams = Depends(ProtectedUserFilterParams),
        session: Session = Depends(get_db_session),
        current_user: AuthUser | None = None,
        _list_result: dict | None = None,
    ):
        _list_result["requested_by"] = current_user.email
        return _list_result

    @router.get("/admin/users")
    @require_role("admin")
    @list_endpoint(ProtectedUserRepository, include_count=True)
    def list_users_for_admin(
        pagination: dict = Depends(pagination_params),
        order_params: dict = Depends(_order_params),
        filter_params: ProtectedUserFilterParams = Depends(ProtectedUserFilterParams),
        session: Session = Depends(get_db_session),
    ):
        return None

    return router


def _seed_test_users(db_test: Session) -> None:
    db_test.query(SampleUser).delete()
    db_test.add_all(
        [
            SampleUser(name="Alpha", email="alpha@example.com"),
            SampleUser(name="Beta", email="beta@example.com"),
        ]
    )
    db_test.commit()


def test_require_auth_works_with_list_endpoint_and_injects_current_user(
    auth_api_client,
    db_test,
):
    _seed_test_users(db_test)
    auth_api_client.app.include_router(_build_router())

    auth_data = auth_api_client.post(
        "/auth/register",
        json={
            "email": "viewer@example.com",
            "password": "password123",
            "display_name": "Viewer",
            "role": "user",
        },
    )
    assert auth_data.status_code == 201

    login_response = auth_api_client.post(
        "/auth/login",
        data={"username": "viewer@example.com", "password": "password123"},
    )
    token = login_response.json()["access_token"]

    response = authenticated_request(auth_api_client, "GET", "/protected/users", token)

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 2
    assert len(data["items"]) == 2
    assert data["requested_by"] == "viewer@example.com"


def test_require_role_works_with_list_endpoint_without_current_user_parameter(
    auth_api_client,
    db_test,
):
    _seed_test_users(db_test)
    auth_api_client.app.include_router(_build_router())

    auth_api_client.post(
        "/auth/register",
        json={
            "email": "member@example.com",
            "password": "password123",
            "display_name": "Member",
            "role": "user",
        },
    )
    user_login = auth_api_client.post(
        "/auth/login",
        data={"username": "member@example.com", "password": "password123"},
    )
    user_token = user_login.json()["access_token"]

    forbidden = authenticated_request(auth_api_client, "GET", "/protected/admin/users", user_token)
    assert forbidden.status_code == 403

    admin_register = auth_api_client.post(
        "/auth/register",
        json={
            "email": "admin-only@example.com",
            "password": "password123",
            "display_name": "Admin",
            "role": "admin",
        },
    )
    assert admin_register.status_code == 201

    admin_login = auth_api_client.post(
        "/auth/login",
        data={"username": "admin-only@example.com", "password": "password123"},
    )
    admin_token = admin_login.json()["access_token"]

    allowed = authenticated_request(auth_api_client, "GET", "/protected/admin/users", admin_token)
    assert allowed.status_code == 200
    assert allowed.json()["total"] == 2

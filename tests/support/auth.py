from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from dataclasses import replace
from typing import Any

from fastapi import APIRouter, FastAPI
from sqlalchemy.exc import IntegrityError

from fast_domain.auth.api.routes import create_auth_router
from fast_domain.auth.config import TenantMount
from fast_domain.auth.dependencies import get_current_active_user
from fast_domain.auth.models import User
from fast_domain.auth.rate_limit import register_rate_limit_exception_handler
from fast_domain.config import config


def two_tenant_mounts() -> list[TenantMount]:
    return [
        TenantMount(
            tenant="a",
            base_path="/a/auth",
            allow_user_registration=True,
            allow_user_registration_in_production=True,
        ),
        TenantMount(
            tenant="b",
            base_path="/b/auth",
            allow_user_registration=True,
            allow_user_registration_in_production=True,
        ),
    ]


def build_auth_app(
    *,
    auth_config: Mapping[str, Any] | None = None,
    extra_routers: Iterable[APIRouter] = (),
    middleware: Callable[[FastAPI], None] | None = None,
) -> FastAPI:
    original_auth = deepcopy(config.auth)
    config.auth = replace(config.auth, **{"enable": True, **(auth_config or {})})

    try:
        app = FastAPI()
        register_rate_limit_exception_handler(app)
        if middleware is not None:
            middleware(app)
        app.include_router(create_auth_router())
        for router in extra_routers:
            app.include_router(router)
        return app
    finally:
        config.auth = original_auth


def login_for_user(client, email: str, password: str) -> str:
    response = client.post(
        "/auth/login",
        data={"username": email, "password": password},
    )
    assert response.status_code == 200
    return response.json()["access_token"]


def raise_integrity_error(message: str) -> None:
    raise IntegrityError("INSERT INTO auth_users ...", {}, Exception(message))


def install_admin_user_override(app: FastAPI) -> None:
    async def override_get_current_active_user():
        return User(
            id=1,
            email="admin@example.com",
            hashed_password="hashed",
            role="admin",
            tenant="default",
            display_name="Admin User",
            is_active=True,
            is_verified=True,
            is_superuser=False,
        )

    app.dependency_overrides[get_current_active_user] = override_get_current_active_user

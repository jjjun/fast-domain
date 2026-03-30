"""Unit tests for authentication decorators."""

from __future__ import annotations

import inspect
from unittest.mock import patch

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient

from fast_domain.auth.decorators import require_auth, require_role
from fast_domain.auth.models import User, UserRole


def _build_user(
    *,
    user_id: int = 1,
    email: str = "user@example.com",
    role: str = "user",
    is_superuser: bool = False,
) -> User:
    return User(
        id=user_id,
        email=email,
        hashed_password="hashed",
        role=role,
        display_name="Test User",
        is_active=True,
        is_verified=True,
        is_superuser=is_superuser,
    )


def _build_app(func, overrides: dict | None = None) -> TestClient:
    app = FastAPI()
    router = APIRouter()
    router.get("/test")(func)
    app.include_router(router)

    if overrides:
        app.dependency_overrides.update(overrides)

    return TestClient(app)


class TestRequireRole:
    def test_decorator_preserves_function_metadata(self):
        @require_role("admin")
        async def test_func():
            """Test function docstring"""
            return "result"

        assert test_func.__name__ == "test_func"
        assert test_func.__doc__ == "Test function docstring"

    def test_decorator_accepts_string_role(self):
        @require_role("admin")
        async def admin_endpoint():
            return "admin area"

        sig = inspect.signature(admin_endpoint)
        assert admin_endpoint.__name__ == "admin_endpoint"
        assert "_auth_current_user" in sig.parameters

    def test_decorator_accepts_enum_role(self):
        @require_role(UserRole.ADMIN)
        async def admin_endpoint():
            return "admin area"

        sig = inspect.signature(admin_endpoint)
        assert admin_endpoint.__name__ == "admin_endpoint"
        assert "_auth_current_user" in sig.parameters

    def test_skips_check_when_auth_disabled(self):
        with patch("fast_domain.auth.decorators.config") as mock_config:
            mock_config.auth.enable = False

            @require_role("admin")
            async def protected_endpoint():
                return {"message": "success without auth"}

            client = _build_app(protected_endpoint)
            response = client.get("/test")

            assert response.status_code == 200
            assert response.json() == {"message": "success without auth"}

    def test_returns_401_when_user_missing(self):
        @require_role("admin")
        async def protected_endpoint():
            return {"message": "ok"}

        from fast_domain.auth.decorators import get_current_user_with_role

        client = _build_app(
            protected_endpoint,
            overrides={
                get_current_user_with_role("admin"): lambda: (_ for _ in ()).throw(RuntimeError("unexpected"))
            },
        )

        response = client.get("/test")
        assert response.status_code == 401

    def test_returns_403_for_insufficient_role(self):
        @require_role("admin")
        async def protected_endpoint():
            return {"message": "ok"}

        regular_user = _build_user(role="user")
        from fast_domain.auth.decorators import get_current_active_user

        async def override_dependency():
            return regular_user

        client = _build_app(protected_endpoint, overrides={get_current_active_user: override_dependency})
        response = client.get("/test")

        assert response.status_code == 403

    def test_injects_current_user_when_parameter_exists(self):
        admin_user = _build_user(role="admin", is_superuser=True)

        @require_role("admin")
        async def protected_endpoint(current_user: User):
            return {"email": current_user.email, "role": current_user.role}

        from fast_domain.auth.decorators import get_current_active_user

        async def override_dependency():
            return admin_user

        client = _build_app(protected_endpoint, overrides={get_current_active_user: override_dependency})
        response = client.get("/test")

        assert response.status_code == 200
        assert response.json() == {"email": "user@example.com", "role": "admin"}

    def test_checks_only_when_current_user_parameter_missing(self):
        admin_user = _build_user(role="admin", is_superuser=True)

        @require_role("admin")
        async def protected_endpoint():
            return {"ok": True}

        from fast_domain.auth.decorators import get_current_active_user

        async def override_dependency():
            return admin_user

        client = _build_app(protected_endpoint, overrides={get_current_active_user: override_dependency})
        response = client.get("/test")

        assert response.status_code == 200
        assert response.json() == {"ok": True}


class TestRequireAuth:
    def test_decorator_preserves_function_metadata(self):
        @require_auth()
        async def test_func():
            """Auth test function"""
            return "result"

        assert test_func.__name__ == "test_func"
        assert test_func.__doc__ == "Auth test function"

    def test_signature_is_inspectable(self):
        @require_auth()
        async def endpoint_with_params(user_id: int):
            return {"user_id": user_id}

        sig = inspect.signature(endpoint_with_params)
        assert "user_id" in sig.parameters

    def test_skips_check_when_auth_disabled(self):
        with patch("fast_domain.auth.decorators.config") as mock_config:
            mock_config.auth.enable = False

            @require_auth()
            async def protected_endpoint():
                return {"message": "no auth needed"}

            client = _build_app(protected_endpoint)
            response = client.get("/test")

            assert response.status_code == 200
            assert response.json() == {"message": "no auth needed"}

    def test_returns_401_when_user_missing(self):
        @require_auth()
        async def protected_endpoint():
            return {"message": "authenticated"}

        client = _build_app(protected_endpoint)
        response = client.get("/test")

        assert response.status_code == 401

    def test_injects_current_user_when_parameter_exists(self):
        user = _build_user()

        @require_auth()
        async def protected_endpoint(current_user: User):
            return {"email": current_user.email, "role": current_user.role}

        from fast_domain.auth.decorators import get_current_active_user

        async def override_dependency():
            return user

        client = _build_app(protected_endpoint, overrides={get_current_active_user: override_dependency})
        response = client.get("/test")

        assert response.status_code == 200
        assert response.json() == {"email": "user@example.com", "role": "user"}

    def test_checks_only_when_current_user_parameter_missing(self):
        user = _build_user()

        @require_auth()
        async def protected_endpoint():
            return {"message": "authenticated"}

        from fast_domain.auth.decorators import get_current_active_user

        async def override_dependency():
            return user

        client = _build_app(protected_endpoint, overrides={get_current_active_user: override_dependency})
        response = client.get("/test")

        assert response.status_code == 200
        assert response.json() == {"message": "authenticated"}


class TestRoleHierarchy:
    def test_admin_role_has_highest_priority(self):
        user = _build_user(role="admin")
        assert user.has_role("admin")
        assert user.has_role("user")
        assert user.has_role("guest")

    def test_user_role_cannot_access_admin_resources(self):
        user = _build_user(user_id=2, role="user")
        assert user.has_role("user")
        assert user.has_role("guest")
        assert not user.has_role("admin")

    def test_guest_role_has_lowest_priority(self):
        user = _build_user(user_id=3, role="guest")
        assert user.has_role("guest")
        assert not user.has_role("user")
        assert not user.has_role("admin")

    def test_superuser_does_not_bypass_role_check(self):
        user = _build_user(user_id=4, role="guest", is_superuser=True)
        assert not user.has_role("admin")
        assert not user.has_role("user")
        assert user.has_role("guest")

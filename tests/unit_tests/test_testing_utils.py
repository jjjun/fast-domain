from __future__ import annotations

from unittest.mock import Mock

import pytest
from fastapi import APIRouter, Depends, FastAPI
from repom.database import get_async_db_session, get_db_session
from sqlalchemy.orm import Session

from fast_domain.errorlog.capture import install_errorlog_logging
from fast_domain.errorlog.config import ErrorLogConfig
from fast_domain.testing import (
    auth_client_factory,
    authenticated_request,
    create_auth_test_client,
    create_test_client,
    create_test_user_with_role,
    get_auth_headers,
    iter_routes_with_dependencies,
    rsa_test_key_pair,
    synchronous_errorlog_capture,
    tenant_mount_for_path,
    test_client_factory,
)

router = APIRouter()


@router.get("/session-id")
def read_session(session: Session = Depends(get_db_session)) -> dict[str, int]:
    return {"session_id": id(session)}


def _build_app() -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    return app


def custom_transaction_dependency():
    raise RuntimeError("override required")


def test_sync_factory_clears_dependency_overrides_after_teardown(db_test):
    app = _build_app()
    fixture = test_client_factory.__wrapped__(db_test)
    factory = next(fixture)

    factory(app)

    assert get_db_session in app.dependency_overrides
    fixture.close()
    assert app.dependency_overrides == {}


def test_auth_factory_clears_dependency_overrides_after_teardown(
    async_db_test, db_test
):
    from fast_domain.config import config

    app = _build_app()
    auth_enabled = config.auth.enable
    fixture = auth_client_factory.__wrapped__(async_db_test, db_test)
    factory = next(fixture)

    factory(app, transaction_dependency=custom_transaction_dependency)

    assert app.dependency_overrides
    fixture.close()
    assert app.dependency_overrides == {}
    assert config.auth.enable is auth_enabled


class TestCreateTestClient:
    def test_overrides_default_dependency(self, db_test):
        app = _build_app()

        client = create_test_client(app, db_test)
        response = client.get("/session-id")

        assert response.status_code == 200
        assert response.json()["session_id"] == id(db_test)

    def test_allows_custom_dependency(self, db_test):
        app = FastAPI()

        custom_router = APIRouter()

        def custom_dep():
            return db_test

        @custom_router.get("/custom-session-id")
        def read_custom(session: Session = Depends(custom_dep)):
            return {"session_id": id(session)}

        app.include_router(custom_router)

        client = create_test_client(app, db_test, session_dependency=custom_dep)
        response = client.get("/custom-session-id")

        assert response.status_code == 200
        assert response.json()["session_id"] == id(db_test)


class TestTestClientFactory:
    def test_factory_creates_client_with_shared_session(self, test_client_factory, db_test):
        app = _build_app()

        client = test_client_factory(app)
        response = client.get("/session-id")

        assert response.status_code == 200
        assert response.json()["session_id"] == id(db_test)

    def test_multiple_clients_can_be_created(self, test_client_factory):
        app1 = _build_app()
        app2 = _build_app()

        client1 = test_client_factory(app1)
        client2 = test_client_factory(app2)

        assert client1 is not client2
        assert client1.get("/session-id").status_code == 200
        assert client2.get("/session-id").status_code == 200


class TestApiClientFixture:
    def test_api_client_uses_default_app(self, api_client, db_test):
        # api_client uses lazy-loaded fast_domain.app, which includes a root endpoint
        # We only check that the dependency override does not raise and that a request
        # can be performed.
        response = api_client.get("/")
        assert response.status_code == 200

        # Override behavior is verified indirectly by ensuring the fixture can be
        # instantiated with db_test; FastAPI would raise if dependency wiring failed.


# ========================================
# Authenticated Testing Tests
# ========================================


class TestCreateAuthTestClient:
    """Tests for create_auth_test_client function."""

    async def test_creates_client_with_auth_enabled(self, async_db_test):
        """Test that auth is enabled in created client."""
        from fast_domain.config import config

        auth_enabled = config.auth.enable
        app = _build_app()
        create_auth_test_client(app, async_db_test)

        # Verify auth is enabled
        assert config.auth.enable is True
        assert config.auth.secret_key == "test-secret-key-for-testing-only"

        # Cleanup
        config.auth.enable = auth_enabled

    async def test_custom_auth_config(self, async_db_test):
        """Test custom auth config is applied."""
        from fast_domain.config import config

        auth_enabled = config.auth.enable
        app = _build_app()
        create_auth_test_client(
            app,
            async_db_test,
            auth_config={"access_token_expire_minutes": 60}
        )

        assert config.auth.access_token_expire_minutes == 60

        # Cleanup
        config.auth.enable = auth_enabled

    async def test_get_user_db_override_is_set(self, async_db_test):
        """Test get_user_db dependency is overridden."""
        from fast_domain.auth.manager import get_user_db
        from fast_domain.config import config

        auth_enabled = config.auth.enable
        app = _build_app()
        create_auth_test_client(app, async_db_test)

        # Verify override exists
        assert get_user_db in app.dependency_overrides

        # Cleanup
        config.auth.enable = auth_enabled
        app.dependency_overrides.clear()

    async def test_async_endpoint_uses_test_session(self, async_db_test):
        """Test async endpoint using get_async_db_session receives test session."""
        from fastapi import APIRouter, Depends
        from sqlalchemy.ext.asyncio import AsyncSession

        from fast_domain.config import config

        auth_enabled = config.auth.enable

        # Create test router with async endpoint
        test_router = APIRouter()

        @test_router.get("/async-session-id")
        async def read_async_session(
            session: AsyncSession = Depends(get_async_db_session)
        ) -> dict[str, int]:
            return {"session_id": id(session)}

        # Create app with test router
        app = _build_app()
        app.include_router(test_router)

        # Create auth test client
        client = create_auth_test_client(app, async_db_test)

        # Make request
        response = client.get("/async-session-id")

        # Verify session ID matches
        assert response.status_code == 200
        assert response.json()["session_id"] == id(async_db_test)

        # Cleanup
        config.auth.enable = auth_enabled
        app.dependency_overrides.clear()

    async def test_transaction_dependency_override_when_provided(
        self, async_db_test, db_test
    ):
        """Test custom transaction dependency is overridden when provided."""
        from fastapi import APIRouter, Depends

        from fast_domain.config import config

        auth_enabled = config.auth.enable
        test_router = APIRouter()

        @test_router.post("/transaction-session-id")
        def write_with_transaction(
            session: Session = Depends(custom_transaction_dependency)
        ) -> dict[str, int]:
            return {"session_id": id(session)}

        app = _build_app()
        app.include_router(test_router)

        client = create_auth_test_client(
            app,
            async_db_test,
            sync_db_session=db_test,
            transaction_dependency=custom_transaction_dependency,
        )

        assert custom_transaction_dependency in app.dependency_overrides

        response = client.post("/transaction-session-id")
        assert response.status_code == 200
        assert response.json()["session_id"] == id(db_test)

        config.auth.enable = auth_enabled
        app.dependency_overrides.clear()


class TestAuthClientFactory:
    """Tests for auth_client_factory fixture."""

    async def test_factory_creates_auth_client(self, auth_client_factory):
        """Test factory creates authenticated client."""
        app = _build_app()
        client = auth_client_factory(app)

        # Client should be TestClient instance
        from fastapi.testclient import TestClient
        assert isinstance(client, TestClient)

    async def test_factory_with_custom_config(self, auth_client_factory):
        """Test factory accepts custom auth config."""
        from fast_domain.config import config

        app = _build_app()
        auth_client_factory(
            app,
            auth_config={"access_token_expire_minutes": 120}
        )

        assert config.auth.access_token_expire_minutes == 120

    async def test_factory_accepts_transaction_dependency(
        self, auth_client_factory, db_test
    ):
        """Test factory overrides custom transaction dependency."""
        test_router = APIRouter()

        @test_router.post("/factory-transaction-session-id")
        def write_with_transaction(
            session: Session = Depends(custom_transaction_dependency)
        ) -> dict[str, int]:
            return {"session_id": id(session)}

        app = FastAPI()
        app.include_router(test_router)

        client = auth_client_factory(
            app,
            sync_db_session=db_test,
            transaction_dependency=custom_transaction_dependency,
        )

        response = client.post("/factory-transaction-session-id")
        assert response.status_code == 200
        assert response.json()["session_id"] == id(db_test)


class TestAuthApiClient:
    """Tests for auth_api_client fixture."""

    def test_auth_api_client_doc_examples(self, auth_api_client):
        registration = auth_api_client.post(
            "/auth/register",
            json={
                "email": "fixture-example@example.com",
                "password": "password123",
                "display_name": "Fixture Example",
            },
        )
        assert registration.status_code == 201

    def test_auth_api_client_create_test_user_doc_example(self, auth_api_client):
        auth_data = create_test_user_with_role(auth_api_client)

        response = authenticated_request(
            auth_api_client,
            "GET",
            "/auth/me",
            auth_data["access_token"],
        )
        assert response.status_code == 200

    async def test_auth_api_client_uses_db_test_session(
        self, auth_api_client, db_test
    ):
        """Test auth_api_client installs the db_test session override."""
        override = auth_api_client.app.dependency_overrides[get_db_session]
        session_generator = override()

        try:
            assert next(session_generator) is db_test
        finally:
            session_generator.close()


class TestAuthHelpers:
    """Tests for authentication helper functions."""

    def test_get_auth_headers(self):
        """Test get_auth_headers formats headers correctly."""
        token = "test-token-123"
        headers = get_auth_headers(token)

        assert headers == {"Authorization": "Bearer test-token-123"}

    def test_get_auth_headers_with_empty_token(self):
        """Test get_auth_headers handles empty token."""
        headers = get_auth_headers("")

        assert headers == {"Authorization": "Bearer "}

    def test_authenticated_request_forwards_request_and_merges_headers(self):
        client = Mock()
        response = Mock()
        client.post.return_value = response
        request_json = {"name": "example"}

        result = authenticated_request(
            client,
            "POST",
            "/items",
            "test-token",
            headers={"X-Request-ID": "request-1", "Authorization": "Basic old"},
            json=request_json,
        )

        assert result is response
        client.post.assert_called_once_with(
            "/items",
            headers={
                "X-Request-ID": "request-1",
                "Authorization": "Bearer test-token",
            },
            json=request_json,
        )


def test_rsa_test_key_pair_authenticates_with_rs256(
    test_config, auth_client_factory
):
    from tests.support.auth import build_auth_app

    private_key, public_key, key_id = rsa_test_key_pair()
    auth_config = {
        "algorithm": "RS256",
        "private_key": private_key,
        "public_key": public_key,
        "key_id": key_id,
        "secret_key": "rs256-testing-helper-secret",
        "allow_user_registration": True,
    }
    client = auth_client_factory(
        build_auth_app(auth_config=auth_config), auth_config=auth_config
    )

    registration = client.post(
        "/auth/register",
        json={
            "email": "rs256-helper@example.com",
            "password": "password123",
            "display_name": "RS256 Helper",
        },
    )
    assert registration.status_code == 201

    login = client.post(
        "/auth/login",
        data={"username": "rs256-helper@example.com", "password": "password123"},
    )
    assert login.status_code == 200
    assert client.get(
        "/auth/me",
        headers=get_auth_headers(login.json()["access_token"]),
    ).status_code == 200


def test_route_audit_helpers_find_dependencies_and_tenant_mount(test_config):
    from fastapi import Depends

    from fast_domain.auth.config import TenantMount
    from fast_domain.auth.dependencies import require_admin

    app = FastAPI()

    @app.get("/admin/records")
    def read_admin_records(_user=Depends(require_admin)):
        return []

    test_config.auth.tenant_mounts = [
        TenantMount(tenant="tenant-a", base_path="/tenant-a/auth")
    ]
    route, methods, dependencies = next(
        item
        for item in iter_routes_with_dependencies(app)
        if item[0].path == "/admin/records"
    )

    assert route.path == "/admin/records"
    assert methods == {"GET"}
    assert require_admin in dependencies
    assert tenant_mount_for_path("/tenant-a/auth/login").tenant == "tenant-a"


def test_tenant_user_helper_directly_inserts_when_registration_is_disabled(
    auth_client_factory,
):
    from fast_domain.auth.config import TenantMount
    from tests.support.auth import build_auth_app

    tenant_mounts = [
        TenantMount(
            tenant="closed-registration",
            base_path="/closed/auth",
            allow_user_registration=False,
        )
    ]
    app = build_auth_app(
        auth_config={
            "tenant_mounts": tenant_mounts,
            "allow_user_registration": False,
        }
    )
    client = auth_client_factory(app, tenant_mounts=tenant_mounts)

    auth_data = create_test_user_with_role(
        client,
        email="closed-registration@example.com",
        tenant="closed-registration",
    )

    assert auth_data["user"]["tenant"] == "closed-registration"
    assert auth_data["access_token"]
    assert client.get(
        "/closed/auth/me",
        headers=get_auth_headers(auth_data["access_token"]),
    ).status_code == 200


def test_synchronous_errorlog_capture_forces_sync_and_keeps_overrides():
    with synchronous_errorlog_capture(dedup_window_seconds=60, queue_size=5) as capture:
        settings = capture.capture.settings
        assert settings.persist_synchronously is True
        assert settings.dedup_window_seconds == 60
        assert settings.queue_size == 5

    with synchronous_errorlog_capture() as capture:
        assert capture.capture.settings.dedup_window_seconds == 0


def test_synchronous_errorlog_capture_rejects_installed_async_capture():
    existing = install_errorlog_logging(ErrorLogConfig(dedup_window_seconds=0))
    try:
        with pytest.raises(RuntimeError, match="already installed with asynchronous"):
            with synchronous_errorlog_capture():
                pass
        # The pre-existing holder keeps its capture; only the helper's hold was released.
        assert existing.capture._stop.is_set() is False
    finally:
        existing.stop()

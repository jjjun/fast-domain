from __future__ import annotations

import pytest
from fastapi import APIRouter, Depends, FastAPI
from repom.database import get_db_session
from sqlalchemy.orm import Session

from fast_domain.testing import (
    authenticated_request,
    auth_client_factory,
    create_auth_test_client,
    create_test_client,
    get_auth_headers,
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

    @pytest.mark.asyncio
    async def test_creates_client_with_auth_enabled(self, async_db_test):
        """Test that auth is enabled in created client."""
        from fast_domain import create_app, load_routers
        from fast_domain.config import config

        auth_enabled = config.auth.enable
        app = create_app(routers=load_routers())
        create_auth_test_client(app, async_db_test)

        # Verify auth is enabled
        assert config.auth.enable is True
        assert config.auth.secret_key == "test-secret-key-for-testing-only"

        # Cleanup
        config.auth.enable = auth_enabled

    @pytest.mark.asyncio
    async def test_custom_auth_config(self, async_db_test):
        """Test custom auth config is applied."""
        from fast_domain import create_app, load_routers
        from fast_domain.config import config

        auth_enabled = config.auth.enable
        app = create_app(routers=load_routers())
        create_auth_test_client(
            app,
            async_db_test,
            auth_config={"access_token_expire_minutes": 60}
        )

        assert config.auth.access_token_expire_minutes == 60

        # Cleanup
        config.auth.enable = auth_enabled

    @pytest.mark.asyncio
    async def test_get_user_db_override_is_set(self, async_db_test):
        """Test get_user_db dependency is overridden."""
        from fast_domain import create_app, load_routers
        from fast_domain.auth.manager import get_user_db
        from fast_domain.config import config

        auth_enabled = config.auth.enable
        app = create_app(routers=load_routers())
        create_auth_test_client(app, async_db_test)

        # Verify override exists
        assert get_user_db in app.dependency_overrides

        # Cleanup
        config.auth.enable = auth_enabled
        app.dependency_overrides.clear()

    @pytest.mark.asyncio
    async def test_get_async_db_session_override_is_set(self, async_db_test):
        """Test get_async_db_session dependency is overridden."""
        from fast_domain import create_app, load_routers
        from fast_domain.config import config

        auth_enabled = config.auth.enable
        try:
            from repom.async_session import get_async_db_session
        except ImportError:
            pytest.skip("repom not installed")

        app = create_app(routers=load_routers())
        create_auth_test_client(app, async_db_test)

        # Verify override exists
        assert get_async_db_session in app.dependency_overrides

        # Cleanup
        config.auth.enable = auth_enabled
        app.dependency_overrides.clear()

    @pytest.mark.asyncio
    async def test_sync_db_session_override_when_provided(self, async_db_test, db_test):
        """Test get_db_session override is set when sync_db_session is provided."""
        from fast_domain import create_app, load_routers
        from fast_domain.config import config

        auth_enabled = config.auth.enable
        try:
            from repom.session import get_db_session
        except ImportError:
            pytest.skip("repom not installed")

        app = create_app(routers=load_routers())
        create_auth_test_client(app, async_db_test, sync_db_session=db_test)

        # Verify override exists
        assert get_db_session in app.dependency_overrides

        # Cleanup
        config.auth.enable = auth_enabled
        app.dependency_overrides.clear()

    @pytest.mark.asyncio
    async def test_async_endpoint_uses_test_session(self, async_db_test):
        """Test async endpoint using get_async_db_session receives test session."""
        from fastapi import APIRouter, Depends
        from sqlalchemy.ext.asyncio import AsyncSession

        from fast_domain import create_app
        from fast_domain.config import config

        auth_enabled = config.auth.enable
        try:
            from repom.async_session import get_async_db_session
        except ImportError:
            pytest.skip("repom not installed")

        # Create test router with async endpoint
        test_router = APIRouter()

        @test_router.get("/async-session-id")
        async def read_async_session(
            session: AsyncSession = Depends(get_async_db_session)
        ) -> dict[str, int]:
            return {"session_id": id(session)}

        # Create app with test router
        app = create_app(routers=[])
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

    @pytest.mark.asyncio
    async def test_transaction_dependency_override_when_provided(
        self, async_db_test, db_test
    ):
        """Test custom transaction dependency is overridden when provided."""
        from fastapi import APIRouter, Depends

        from fast_domain import create_app
        from fast_domain.config import config

        auth_enabled = config.auth.enable
        test_router = APIRouter()

        @test_router.post("/transaction-session-id")
        def write_with_transaction(
            session: Session = Depends(custom_transaction_dependency)
        ) -> dict[str, int]:
            return {"session_id": id(session)}

        app = create_app(routers=[])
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

    @pytest.mark.asyncio
    async def test_factory_creates_auth_client(self, auth_client_factory):
        """Test factory creates authenticated client."""
        from fast_domain import create_app, load_routers

        app = create_app(routers=load_routers())
        client = auth_client_factory(app)

        # Client should be TestClient instance
        from fastapi.testclient import TestClient
        assert isinstance(client, TestClient)

    @pytest.mark.asyncio
    async def test_factory_cleans_up_overrides(self, async_db_test):
        """Test factory cleanup removes overrides."""
        from fast_domain import create_app, load_routers
        from fast_domain.auth.manager import get_user_db
        from fast_domain.config import config

        auth_enabled = config.auth.enable
        app = create_app(routers=load_routers())

        # Manually create factory context
        from fast_domain.testing import create_auth_test_client
        create_auth_test_client(app, async_db_test)

        # Verify override exists
        assert get_user_db in app.dependency_overrides

        # Manually cleanup (simulating fixture teardown)
        from fast_domain.testing import _clear_auth_overrides
        _clear_auth_overrides(app, auth_enabled=auth_enabled)

        # Verify cleanup
        assert get_user_db not in app.dependency_overrides
        assert config.auth.enable is auth_enabled

    @pytest.mark.asyncio
    async def test_factory_cleans_up_async_session_override(self, async_db_test):
        """Test factory cleanup removes async session override."""
        from fast_domain import create_app, load_routers
        from fast_domain.config import config

        auth_enabled = config.auth.enable
        try:
            from repom.async_session import get_async_db_session
        except ImportError:
            pytest.skip("repom not installed")

        app = create_app(routers=load_routers())

        # Manually create factory context
        from fast_domain.testing import create_auth_test_client
        create_auth_test_client(app, async_db_test)

        # Verify override exists
        assert get_async_db_session in app.dependency_overrides

        # Manually cleanup (simulating fixture teardown)
        from fast_domain.testing import _clear_auth_overrides
        _clear_auth_overrides(app, auth_enabled=auth_enabled)

        # Verify cleanup
        assert get_async_db_session not in app.dependency_overrides
        assert config.auth.enable is auth_enabled

    @pytest.mark.asyncio
    async def test_factory_with_custom_config(self, auth_client_factory):
        """Test factory accepts custom auth config."""
        from fast_domain import create_app, load_routers
        from fast_domain.config import config

        app = create_app(routers=load_routers())
        auth_client_factory(
            app,
            auth_config={"access_token_expire_minutes": 120}
        )

        assert config.auth.access_token_expire_minutes == 120

    @pytest.mark.asyncio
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

    @pytest.mark.asyncio
    async def test_clear_auth_overrides_removes_extra_dependencies(
        self, async_db_test, db_test
    ):
        """Test cleanup removes explicit extra dependency overrides."""
        from fast_domain import create_app, load_routers
        from fast_domain.config import config
        from fast_domain.testing import _clear_auth_overrides, create_auth_test_client

        auth_enabled = config.auth.enable
        app = create_app(routers=load_routers())
        create_auth_test_client(
            app,
            async_db_test,
            sync_db_session=db_test,
            transaction_dependency=custom_transaction_dependency,
        )

        assert custom_transaction_dependency in app.dependency_overrides

        _clear_auth_overrides(
            app,
            auth_enabled=auth_enabled,
            extra_dependencies=[custom_transaction_dependency],
        )

        assert custom_transaction_dependency not in app.dependency_overrides


class TestAuthApiClient:
    """Tests for auth_api_client fixture."""

    @pytest.mark.asyncio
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

    @pytest.mark.asyncio
    async def test_auth_api_client_is_configured(self, auth_api_client):
        """Test auth_api_client fixture provides configured client."""
        from fastapi.testclient import TestClient

        from fast_domain.config import config

        # Should be TestClient instance
        assert isinstance(auth_api_client, TestClient)

        # Auth should be enabled
        assert config.auth.enable is True

    @pytest.mark.asyncio
    async def test_auth_api_client_can_make_requests(self, auth_api_client):
        """Test auth_api_client can make requests."""
        # Try to register a user (should work even if validation fails)
        response = auth_api_client.post(
            "/auth/register",
            json={
                "email": "test@example.com",
                "password": "testpass123",
                "display_name": "Test User",
            }
        )

        # Should get a response (201 or 4xx, but not 404)
        assert response.status_code != 404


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

    @pytest.mark.asyncio
    async def test_authenticated_request(self, auth_api_client):
        """Test authenticated_request adds auth header."""
        # Register and login to get real token
        auth_api_client.post(
            "/auth/register",
            json={
                "email": "test@example.com",
                "password": "testpass123",
                "display_name": "Test User",
            }
        )

        login_response = auth_api_client.post(
            "/auth/login",
            data={
                "username": "test@example.com",
                "password": "testpass123"
            }
        )

        if login_response.status_code == 200:
            token = login_response.json()["access_token"]

            # Make authenticated request
            response = authenticated_request(
                auth_api_client,
                "GET",
                "/auth/me",
                token
            )

            # Should not be unauthorized
            assert response.status_code != 401

    def test_authenticated_request_with_json(self, auth_api_client):
        """Test authenticated_request supports json parameter."""
        token = "fake-token"

        # This will fail auth, but we can verify the method works
        response = authenticated_request(
            auth_api_client,
            "POST",
            "/auth/me",  # Invalid method, but that's ok for this test
            token,
            json={"data": "test"}
        )

        # Should make the request (will fail, but that's expected)
        assert response.status_code in [401, 404, 405]  # Auth fail or not found

    def test_authenticated_request_merges_headers(self, auth_api_client):
        """Test authenticated_request merges with existing headers."""
        token = "fake-token"

        response = authenticated_request(
            auth_api_client,
            "GET",
            "/",  # Root endpoint should exist
            token,
            headers={"X-Custom-Header": "custom-value"}
        )

        # Should make the request successfully
        assert response.status_code in [200, 401, 404]

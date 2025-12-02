from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI
from sqlalchemy.orm import Session

from fast_domain.testing import api_client, create_test_client, test_client_factory
from repom.session import get_db_session


router = APIRouter()


@router.get("/session-id")
def read_session(session: Session = Depends(get_db_session)) -> dict[str, int]:
    return {"session_id": id(session)}


def _build_app() -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    return app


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

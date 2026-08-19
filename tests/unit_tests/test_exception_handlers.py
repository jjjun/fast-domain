from __future__ import annotations

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from repom import NulByteError
from repom.database import get_async_db_session
from starlette.middleware.exceptions import ExceptionMiddleware

from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.exception_handlers import (
    DEFAULT_EXCEPTION_STATUS_CODES,
    build_exception_handler,
    exception_handlers_lifespan,
    register_exception_handlers,
)
from fast_domain.exceptions import (
    ConflictError,
    DuplicateResourceError,
    ExternalAPIPaymentRequiredError,
    ResourceNotFoundError,
    ValidationError,
)


class ProjectOnlyError(Exception):
    pass


def test_default_exception_status_codes_include_common_service_errors():
    assert DEFAULT_EXCEPTION_STATUS_CODES[ResourceNotFoundError] == 404
    assert DEFAULT_EXCEPTION_STATUS_CODES[ConflictError] == 409
    assert DEFAULT_EXCEPTION_STATUS_CODES[DuplicateResourceError] == 409
    assert DEFAULT_EXCEPTION_STATUS_CODES[ValidationError] == 422
    assert DEFAULT_EXCEPTION_STATUS_CODES[NulByteError] == 422
    assert DEFAULT_EXCEPTION_STATUS_CODES[ExternalAPIPaymentRequiredError] == 402


def test_register_exception_handlers_maps_default_exceptions_to_json_response():
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/duplicate")
    async def duplicate():
        raise DuplicateResourceError("already exists")

    response = TestClient(app).get("/duplicate")

    assert response.status_code == 409
    assert response.json() == {"detail": "already exists"}


@pytest.mark.asyncio
async def test_register_exception_handlers_maps_nul_byte_request_to_unprocessable_entity(
    async_db_test,
):
    app = FastAPI()
    register_exception_handlers(app)

    async def override_session():
        yield async_db_test

    app.dependency_overrides[get_async_db_session] = override_session

    @app.post("/nul-byte")
    async def nul_byte(session=Depends(get_async_db_session)):
        session.add(AssetItemTagModel(name="bad\x00name"))
        await session.commit()
        return {"ok": True}

    with TestClient(app) as client:
        response = client.post("/nul-byte")

    assert response.status_code == 422
    assert "asset_item_tags.name" in response.json()["detail"]


def test_register_exception_handlers_accepts_project_specific_mapping():
    app = FastAPI()
    register_exception_handlers(app, {ProjectOnlyError: 418})

    @app.get("/project")
    async def project():
        raise ProjectOnlyError("project-specific")

    response = TestClient(app).get("/project")

    assert response.status_code == 418
    assert response.json() == {"detail": "project-specific"}


def test_register_exception_handlers_does_not_rebuild_middleware_stack():
    app = FastAPI()
    sentinel = object()
    app.middleware_stack = sentinel

    register_exception_handlers(app)

    assert app.middleware_stack is sentinel


def test_register_exception_handlers_syncs_nul_byte_handler_to_built_middleware_stack():
    app = FastAPI()
    app.middleware_stack = app.build_middleware_stack()

    register_exception_handlers(app)

    assert NulByteError in app.exception_handlers

    middleware = app.middleware_stack
    while not isinstance(middleware, ExceptionMiddleware):
        middleware = middleware.app
    assert NulByteError in middleware._exception_handlers


def test_build_exception_handler_can_exclude_default_mapping():
    handler = build_exception_handler({ProjectOnlyError: 418}, include_default=False)

    assert handler.status_codes == {ProjectOnlyError: 418}


def test_exception_handlers_lifespan_registers_handlers_on_startup():
    app = FastAPI(lifespan=exception_handlers_lifespan())

    @app.get("/validation")
    async def validation():
        raise ValidationError("bad input")

    with TestClient(app) as client:
        response = client.get("/validation")

    assert response.status_code == 422
    assert response.json() == {"detail": "bad input"}

from __future__ import annotations

import json
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from repom import NulByteError
from repom.database import get_async_db_session
from starlette.middleware.exceptions import ExceptionMiddleware
from starlette.requests import Request

from fast_domain.assets.api.common import raise_http_from_service_exception
from fast_domain.assets.models.asset_item_tag import AssetItemTagModel
from fast_domain.assets.services.asset_create_service import AssetCreateService
from fast_domain.exception_handlers import (
    DEFAULT_EXCEPTION_MESSAGES,
    DEFAULT_EXCEPTION_STATUS_CODES,
    build_exception_handler,
    exception_handlers_lifespan,
    register_exception_handlers,
)
from fast_domain.exceptions import (
    ConflictError,
    DuplicateResourceError,
    ExternalAPIError,
    ExternalAPIPaymentRequiredError,
    ResourceNotFoundError,
    ServiceError,
    ServiceUnavailableError,
    ValidationError,
)


class ProjectOnlyError(Exception):
    pass


class ProjectValidationError(ValidationError):
    pass


class UnmappedError(Exception):
    pass


class ErrorlogCapture:
    def __init__(self):
        self.status_codes: list[int] = []
        self.messages: list[str] = []

    def capture_handled_exception(self, request, exc, status_code):
        self.status_codes.append(status_code)
        self.messages.append(str(exc))


def test_default_exception_status_codes_include_common_service_errors():
    assert DEFAULT_EXCEPTION_STATUS_CODES[ResourceNotFoundError] == 404
    assert DEFAULT_EXCEPTION_STATUS_CODES[ConflictError] == 409
    assert DEFAULT_EXCEPTION_STATUS_CODES[DuplicateResourceError] == 409
    assert DEFAULT_EXCEPTION_STATUS_CODES[ValidationError] == 422
    assert DEFAULT_EXCEPTION_STATUS_CODES[NulByteError] == 422
    assert DEFAULT_EXCEPTION_STATUS_CODES[ExternalAPIPaymentRequiredError] == 402
    assert DEFAULT_EXCEPTION_STATUS_CODES[ServiceUnavailableError] == 503


def test_default_exception_messages_include_nul_byte_error():
    assert DEFAULT_EXCEPTION_MESSAGES[NulByteError] == (
        "Request contains a NUL (0x00) byte that cannot be stored"
    )


def test_register_exception_handlers_maps_default_exceptions_to_json_response():
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/duplicate")
    async def duplicate():
        raise DuplicateResourceError("already exists")

    response = TestClient(app).get("/duplicate")

    assert response.status_code == 409
    assert response.json() == {"detail": "already exists"}


def test_register_exception_handlers_maps_subclass_to_mapped_base_status_and_captures_it():
    app = FastAPI()
    capture = ErrorlogCapture()
    app.state.errorlog_capture = capture
    register_exception_handlers(app)

    @app.get("/project-validation")
    async def project_validation():
        raise ProjectValidationError("project-specific invalid input")

    response = TestClient(app).get("/project-validation")

    assert response.status_code == 422
    assert response.json() == {"detail": "project-specific invalid input"}
    assert capture.status_codes == [422]


def test_register_exception_handlers_prefers_explicit_subclass_mapping_over_base_mapping():
    app = FastAPI()
    register_exception_handlers(app, {ExternalAPIError: 502})

    @app.get("/payment-required")
    async def payment_required():
        raise ExternalAPIPaymentRequiredError("upgrade required")

    response = TestClient(app).get("/payment-required")

    assert response.status_code == 402


@pytest.mark.asyncio
async def test_build_exception_handler_uses_500_for_unmapped_exception():
    app = FastAPI()
    request = Request({"type": "http", "app": app})
    handler = build_exception_handler()

    response = await handler(request, UnmappedError("unexpected"))

    assert response.status_code == 500


@pytest.mark.asyncio
async def test_register_exception_handlers_maps_nul_byte_request_to_unprocessable_entity(
    async_db_test,
):
    app = FastAPI()
    capture = ErrorlogCapture()
    app.state.errorlog_capture = capture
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
    assert "asset_item_tags.name" not in response.json()["detail"]
    assert response.json()["detail"] == (
        "Request contains a NUL (0x00) byte that cannot be stored"
    )
    assert any("asset_item_tags.name" in message for message in capture.messages)


def test_register_exception_handlers_sanitizes_nul_byte_error_from_asset_create_service(
    monkeypatch: pytest.MonkeyPatch,
):
    app = FastAPI()
    capture = ErrorlogCapture()
    app.state.errorlog_capture = capture
    register_exception_handlers(app)
    strategy = Mock()
    strategy.create_asset = AsyncMock(side_effect=NulByteError("asset_items.title", 3))
    monkeypatch.setattr(
        "fast_domain.assets.services.asset_create_service.StrategyFactory.get_strategy",
        lambda asset_type: strategy,
    )

    @app.post("/asset-create")
    async def create_asset(title: str):
        service = AssetCreateService(session=Mock())
        return await service.create_asset(
            "link",
            title=title,
            url="https://example.com",
            source="unit",
        )

    response = TestClient(app).post("/asset-create", params={"title": "bad\x00title"})

    assert response.status_code == 422
    assert "asset_items.title" not in response.json()["detail"]
    assert response.json()["detail"] == (
        "Request contains a NUL (0x00) byte that cannot be stored"
    )
    assert any("asset_items.title" in message for message in capture.messages)


def test_raise_http_from_service_exception_reraises_nul_byte_error():
    error = NulByteError("asset_items.title", 3)

    with pytest.raises(NulByteError) as raised:
        raise_http_from_service_exception(error)

    assert raised.value is error


def test_raise_http_from_service_exception_hides_unmapped_service_error_details():
    error = ServiceError("[SQL: SELECT secret] /abs/path")

    with pytest.raises(HTTPException) as raised:
        raise_http_from_service_exception(error)

    assert raised.value.status_code == 500
    assert raised.value.detail == "Internal asset service error"
    assert "SELECT secret" not in raised.value.detail
    assert "/abs/path" not in raised.value.detail


def test_raise_http_from_service_exception_preserves_authored_value_error():
    with pytest.raises(HTTPException) as raised:
        raise_http_from_service_exception(ValueError("URL host is blocked: example.com"))

    assert raised.value.status_code == 400
    assert raised.value.detail == "URL host is blocked: example.com"


def test_register_exception_handlers_accepts_project_specific_mapping():
    app = FastAPI()
    register_exception_handlers(
        app,
        {ProjectOnlyError: 418},
        {ProjectOnlyError: "project-specific public message"},
    )

    @app.get("/project")
    async def project():
        raise ProjectOnlyError("project-specific")

    response = TestClient(app).get("/project")

    assert response.status_code == 418
    assert response.json() == {"detail": "project-specific public message"}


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
    assert handler.messages == {}


@pytest.mark.asyncio
async def test_build_exception_handler_without_default_messages_uses_exception_message():
    app = FastAPI()
    request = Request({"type": "http", "app": app})
    handler = build_exception_handler({NulByteError: 422}, include_default=False)

    response = await handler(request, NulByteError("items.name", 3))

    assert response.status_code == 422
    assert json.loads(response.body) == {
        "detail": "NUL (0x00) byte at offset 3 in column 'items.name' is not storable"
    }


@pytest.mark.asyncio
async def test_build_exception_handler_resolves_message_and_status_independently():
    app = FastAPI()
    request = Request({"type": "http", "app": app})
    handler = build_exception_handler(
        {ProjectValidationError: 400},
        {ValidationError: "invalid request"},
        include_default=False,
    )

    response = await handler(request, ProjectValidationError("internal detail"))

    assert response.status_code == 400
    assert json.loads(response.body) == {"detail": "invalid request"}


def test_exception_handlers_lifespan_registers_handlers_on_startup():
    app = FastAPI(lifespan=exception_handlers_lifespan())

    @app.get("/validation")
    async def validation():
        raise ValidationError("bad input")

    with TestClient(app) as client:
        response = client.get("/validation")

    assert response.status_code == 422
    assert response.json() == {"detail": "bad input"}

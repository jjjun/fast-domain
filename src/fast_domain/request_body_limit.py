"""ASGI middleware for limiting the total size of incoming HTTP request bodies."""

from fastapi import HTTPException, Request
from fastapi.routing import APIRoute
from starlette.responses import PlainTextResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send


def _content_length_exceeds_limit(scope: Scope, max_body_bytes: int) -> bool:
    for name, value in scope.get("headers", []):
        if name.lower() != b"content-length":
            continue
        try:
            content_length = int(value)
        except ValueError:
            continue
        if content_length > max_body_bytes:
            return True
    return False


class RequestBodyLimitMiddleware:
    """Reject requests whose received body exceeds the configured byte limit."""

    def __init__(self, app: ASGIApp, max_body_bytes: int | None) -> None:
        if max_body_bytes is not None and max_body_bytes <= 0:
            raise ValueError("max_body_bytes must be greater than zero")
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or self.max_body_bytes is None:
            await self.app(scope, receive, send)
            return

        if self._content_length_exceeds_limit(scope):
            await self._respond_too_large(scope, receive, send)
            return

        received_bytes = 0
        rejected = False
        response_started = False
        limit_response_sent = False

        async def limited_send(message: Message) -> None:
            nonlocal response_started
            if limit_response_sent:
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        async def limited_receive() -> Message:
            nonlocal received_bytes, rejected, limit_response_sent
            if rejected:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > self.max_body_bytes:
                    rejected = True
                    if not response_started:
                        limit_response_sent = True
                        await self._respond_too_large(scope, receive, send)
                    return {"type": "http.disconnect"}
            return message

        try:
            await self.app(scope, limited_receive, limited_send)
        except Exception:
            if not limit_response_sent:
                raise

    def _content_length_exceeds_limit(self, scope: Scope) -> bool:
        return _content_length_exceeds_limit(scope, self.max_body_bytes)

    @staticmethod
    async def _respond_too_large(scope: Scope, receive: Receive, send: Send) -> None:
        response = PlainTextResponse("Request body too large", status_code=413)
        await response(scope, receive, send)


class _RequestBodyTooLarge(HTTPException):
    def __init__(self) -> None:
        super().__init__(status_code=413, detail="Request body too large")


class BodyLimitedAPIRoute(APIRoute):
    """Apply a route-specific request-body cap before FastAPI parses the body."""

    max_body_bytes: int | None = None

    def get_route_handler(self):
        route_handler = super().get_route_handler()
        max_body_bytes = self.max_body_bytes
        if max_body_bytes is None:
            return route_handler

        _validate_route_body_limit(max_body_bytes)

        async def limited_route_handler(request: Request) -> Response:
            if _content_length_exceeds_limit(request.scope, max_body_bytes):
                return PlainTextResponse("Request body too large", status_code=413)

            receive = request.receive
            received_bytes = 0

            async def limited_receive() -> Message:
                nonlocal received_bytes
                message = await receive()
                if message["type"] == "http.request":
                    received_bytes += len(message.get("body", b""))
                    if received_bytes > max_body_bytes:
                        raise _RequestBodyTooLarge()
                return message

            try:
                limited_request = Request(request.scope, limited_receive)
                return await route_handler(limited_request)
            except _RequestBodyTooLarge:
                return PlainTextResponse("Request body too large", status_code=413)

        return limited_route_handler


def _validate_route_body_limit(max_body_bytes: int) -> None:
    if max_body_bytes <= 0:
        raise ValueError("max_body_bytes must be greater than zero")

    from fast_domain.config import config

    global_limit = config.files.get_max_request_body_bytes()
    if global_limit is not None and max_body_bytes > global_limit:
        raise ValueError(
            "max_body_bytes must not exceed the effective global request body limit"
        )


def body_limited_route_class(max_body_bytes: int) -> type[BodyLimitedAPIRoute]:
    """Return an APIRoute subclass configured with a tighter body limit."""
    _validate_route_body_limit(max_body_bytes)
    route_limit = max_body_bytes

    class ConfiguredBodyLimitedAPIRoute(BodyLimitedAPIRoute):
        max_body_bytes = route_limit

    return ConfiguredBodyLimitedAPIRoute

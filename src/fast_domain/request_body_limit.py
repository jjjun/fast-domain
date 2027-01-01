"""ASGI middleware and route class for limiting the size of HTTP request bodies.

``RequestBodyLimitMiddleware`` enforces an overall cap and, when configured, lower
caps for JSON and urlencoded bodies. ``BodyLimitedAPIRoute`` gives one route its own
cap, which replaces the JSON and urlencoded caps but not the overall cap.
"""

import email.message

from fastapi import HTTPException, Request
from fastapi.routing import APIRoute
from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_CONTENT_TYPE_CAP_STATE_KEY = "fast_domain_content_type_cap_state"


class _ContentTypeCapState:
    """Whether the JSON and urlencoded caps still apply to one request.

    The middleware runs before routing, so it cannot know on entry whether the
    route declares its own cap. It puts this object into the ASGI scope and reads
    it each time the body is read. ``BodyLimitedAPIRoute`` clears ``enforced``
    before it reads anything.
    """

    __slots__ = ("enforced",)

    def __init__(self) -> None:
        self.enforced = True


def _is_json(content_type: str | None) -> bool:
    """Apply the rule by which ``fastapi.routing`` parses a body as JSON.

    A body without a content type counts as JSON: FastAPI parses it when
    ``strict_content_type`` is off.
    """
    if not content_type:
        return True
    message = email.message.Message()
    message["content-type"] = content_type
    if message.get_content_maintype() != "application":
        return False
    subtype = message.get_content_subtype()
    return subtype == "json" or subtype.endswith("+json")


def _is_urlencoded(content_type: str) -> bool:
    """Recognize every content type that Starlette parses as an urlencoded form.

    Starlette compares the main type from ``parse_options_header``. That function
    also parses the parameters, and the time it takes grows with them. This runs
    for every request, so only the part before the first ``;`` is looked at: the
    main type has no quotes, so the parser splits at the same place.
    """
    main_type = content_type.partition(";")[0].strip().lower()
    return main_type == "application/x-www-form-urlencoded"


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
    """Reject requests whose received body exceeds a configured byte limit.

    ``max_body_bytes`` is the overall cap. It applies to every request, and a
    larger declared ``Content-Length`` is rejected on entry.

    ``max_json_body_bytes`` and ``max_urlencoded_body_bytes`` apply to bodies of
    that content type. They are checked when the body is read, because a route
    that declares its own cap replaces them (see ``BodyLimitedAPIRoute``).

    ``None`` means no such cap.
    """

    def __init__(
        self,
        app: ASGIApp,
        max_body_bytes: int | None,
        *,
        max_json_body_bytes: int | None = None,
        max_urlencoded_body_bytes: int | None = None,
    ) -> None:
        for name, cap in (
            ("max_body_bytes", max_body_bytes),
            ("max_json_body_bytes", max_json_body_bytes),
            ("max_urlencoded_body_bytes", max_urlencoded_body_bytes),
        ):
            if cap is not None and cap <= 0:
                raise ValueError(f"{name} must be greater than zero")
        self.app = app
        self.max_body_bytes = max_body_bytes
        self.max_json_body_bytes = max_json_body_bytes
        self.max_urlencoded_body_bytes = max_urlencoded_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        overall_cap = self.max_body_bytes
        if overall_cap is not None and _content_length_exceeds_limit(
            scope, overall_cap
        ):
            await self._respond_too_large(scope, receive, send)
            return

        content_type_cap = self._get_content_type_cap(scope)
        if overall_cap is None and content_type_cap is None:
            await self.app(scope, receive, send)
            return

        # A mounted app can have this middleware too. All of them share one state,
        # so a route cap replaces the content-type caps of each.
        cap_state = scope.setdefault(
            _CONTENT_TYPE_CAP_STATE_KEY, _ContentTypeCapState()
        )
        declared_over_content_type_cap = (
            content_type_cap is not None
            and _content_length_exceeds_limit(scope, content_type_cap)
        )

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

        async def reject() -> Message:
            nonlocal rejected, limit_response_sent
            rejected = True
            if not response_started:
                limit_response_sent = True
                await self._respond_too_large(scope, receive, send)
            return {"type": "http.disconnect"}

        def received_too_much() -> bool:
            if overall_cap is not None and received_bytes > overall_cap:
                return True
            return (
                content_type_cap is not None
                and cap_state.enforced
                and received_bytes > content_type_cap
            )

        async def limited_receive() -> Message:
            nonlocal received_bytes
            if rejected:
                return {"type": "http.disconnect"}
            if declared_over_content_type_cap and cap_state.enforced:
                return await reject()
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_too_much():
                    return await reject()
            return message

        try:
            await self.app(scope, limited_receive, limited_send)
        except Exception:
            if not limit_response_sent:
                raise

    def _get_content_type_cap(self, scope: Scope) -> int | None:
        if self.max_json_body_bytes is None and self.max_urlencoded_body_bytes is None:
            return None
        content_type = Headers(scope=scope).get("content-type")
        if _is_json(content_type):
            return self.max_json_body_bytes
        if _is_urlencoded(content_type):
            return self.max_urlencoded_body_bytes
        return None

    @staticmethod
    async def _respond_too_large(scope: Scope, receive: Receive, send: Send) -> None:
        response = PlainTextResponse("Request body too large", status_code=413)
        await response(scope, receive, send)


class _RequestBodyTooLarge(HTTPException):
    def __init__(self) -> None:
        super().__init__(status_code=413, detail="Request body too large")


class BodyLimitedAPIRoute(APIRoute):
    """Apply a route-specific request-body cap before FastAPI parses the body.

    The route cap replaces the JSON and urlencoded caps of
    ``RequestBodyLimitMiddleware``, whether it is lower or higher than they are.
    The overall cap still applies.
    """

    max_body_bytes: int | None = None

    def get_route_handler(self):
        route_handler = super().get_route_handler()
        max_body_bytes = self.max_body_bytes
        if max_body_bytes is None:
            return route_handler

        _validate_route_body_limit(max_body_bytes)

        async def limited_route_handler(request: Request) -> Response:
            cap_state = request.scope.get(_CONTENT_TYPE_CAP_STATE_KEY)
            if cap_state is not None:
                cap_state.enforced = False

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
    """Return an APIRoute subclass configured with its own body limit.

    The limit must not exceed the overall cap. It may exceed the JSON and
    urlencoded caps, which it replaces.
    """
    _validate_route_body_limit(max_body_bytes)
    route_limit = max_body_bytes

    class ConfiguredBodyLimitedAPIRoute(BodyLimitedAPIRoute):
        max_body_bytes = route_limit

    return ConfiguredBodyLimitedAPIRoute

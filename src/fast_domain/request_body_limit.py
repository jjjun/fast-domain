"""ASGI middleware for limiting the total size of incoming HTTP request bodies."""

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send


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
        for name, value in scope.get("headers", []):
            if name.lower() != b"content-length":
                continue
            try:
                content_length = int(value)
            except ValueError:
                continue
            if content_length > self.max_body_bytes:
                return True
        return False

    @staticmethod
    async def _respond_too_large(scope: Scope, receive: Receive, send: Send) -> None:
        response = PlainTextResponse("Request body too large", status_code=413)
        await response(scope, receive, send)

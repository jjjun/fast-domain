from collections.abc import AsyncIterable, Mapping
from dataclasses import dataclass, field, replace

from starlette.responses import Response

from fast_domain.sse.format import SSEEvent, format_sse_event


@dataclass(frozen=True)
class SSEConfig:
    """Shared response settings for server-sent event endpoints.

    Resolve authentication before constructing the stream. Stream bodies that
    need database reads should open short-lived sessions per tick instead of
    keeping an auth session or request-scoped session alive for the stream.
    """

    ping: int = 15
    retry: int | None = 3000
    media_type: str = "text/event-stream"
    cache_control: str = "no-cache"
    connection: str = "keep-alive"
    x_accel_buffering: str = "no"
    extra_headers: Mapping[str, str] = field(default_factory=dict)

    def response_headers(self) -> dict[str, str]:
        headers = {
            "Cache-Control": self.cache_control,
            "Connection": self.connection,
            "X-Accel-Buffering": self.x_accel_buffering,
        }
        headers.update(self.extra_headers)
        return headers


SSEMessage = SSEEvent | str | bytes


def sse_response(
    events: AsyncIterable[SSEMessage],
    config: SSEConfig | None = None,
) -> Response:
    """Build a Starlette response for a server-sent event stream."""
    from sse_starlette import EventSourceResponse

    resolved_config = config or SSEConfig()
    return EventSourceResponse(
        _encode_events(events, resolved_config),
        headers=resolved_config.response_headers(),
        media_type=resolved_config.media_type,
        ping=resolved_config.ping,
    )


async def _encode_events(
    events: AsyncIterable[SSEMessage],
    config: SSEConfig,
) -> AsyncIterable[bytes]:
    async for event in events:
        if isinstance(event, bytes):
            yield event
            continue

        if isinstance(event, SSEEvent):
            if event.retry is None and config.retry is not None:
                event = replace(event, retry=config.retry)
            yield format_sse_event(event).encode("utf-8")
            continue

        yield format_sse_event(
            SSEEvent(data=event, retry=config.retry),
        ).encode("utf-8")

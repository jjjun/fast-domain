import json
from dataclasses import dataclass


@dataclass(frozen=True)
class SSEEvent:
    """Server-sent event payload before wire formatting."""

    data: str
    event: str | None = None
    id: str | None = None
    retry: int | None = None

    @classmethod
    def json(
        cls,
        data: object,
        *,
        event: str | None = None,
        id: str | None = None,
        retry: int | None = None,
    ) -> "SSEEvent":
        """Build an event whose ``data`` is a compact JSON serialization.

        Serializes ``data`` with ``ensure_ascii=False`` and compact separators
        so structured (dict/list) payloads stay readable on the wire. The
        resulting ``data`` is a plain ``str``; wire formatting is unchanged.
        """
        return cls(
            data=json.dumps(data, ensure_ascii=False, separators=(",", ":")),
            event=event,
            id=id,
            retry=retry,
        )


def format_sse_event(event: SSEEvent) -> str:
    """Format an ``SSEEvent`` using the text/event-stream wire format."""
    lines: list[str] = []

    if event.event is not None:
        lines.append(_format_single_line_field("event", event.event))

    data = str(event.data).replace("\r\n", "\n").replace("\r", "\n")
    for line in data.split("\n"):
        lines.append(f"data: {line}")

    if event.id is not None:
        lines.append(_format_single_line_field("id", event.id))

    if event.retry is not None:
        if event.retry < 0:
            raise ValueError("SSE retry must be greater than or equal to zero")
        lines.append(f"retry: {event.retry}")

    return "\n".join(lines) + "\n\n"


def _format_single_line_field(field_name: str, value: str) -> str:
    value = str(value)
    if "\r" in value or "\n" in value:
        raise ValueError(f"SSE {field_name} field must be a single line")
    return f"{field_name}: {value}"

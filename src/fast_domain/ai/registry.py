"""Tool registry and ``@mcp_tool`` decorator for the ai feature.

Tool definitions register themselves into a module-level registry as an import
side effect. The ai feature imports the built-in tool package and every package
listed in ``config.ai.tool_packages`` at setup time, which triggers
registration. The registry is independent of the underlying MCP library: only
the server bridge (``server.py``) and the stdio transport (``stdio.py``) depend
on ``mcp``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict, Union


@dataclass(frozen=True)
class ToolImage:
    """An image a tool returns next to its structured content.

    ``data`` is the image file itself (the server bridge encodes it), and
    ``mime_type`` says what it is (``image/jpeg``, ``image/png``, ``image/gif``
    or ``image/webp``). ``caption`` is a short text placed right before the
    image, so that a client shown several images can tell which is which.
    """

    data: bytes
    mime_type: str
    caption: str | None = None


@dataclass(frozen=True)
class ToolResult:
    """What a tool returns when a dict is not enough: its dict and images.

    ``structured`` is the same JSON-serializable dict a handler would return
    by itself. The server bridge sends it as it sends a dict result (the JSON
    text and the structured content) and adds ``images`` after the text. A
    handler that has no image keeps returning a dict.
    """

    structured: Dict[str, Any]
    images: tuple[ToolImage, ...] = ()


# A tool handler receives the validated argument dict and returns structured
# content (a JSON-serializable dict), or a ToolResult when it also returns
# images. Handlers may be sync or async; the server bridge offloads sync
# handlers to a worker thread so blocking DB work does not stall the event loop.
ToolReturn = Union[Dict[str, Any], ToolResult]
ToolHandler = Callable[[Dict[str, Any]], Union[ToolReturn, Awaitable[ToolReturn]]]


@dataclass(frozen=True)
class ToolDefinition:
    """A single MCP tool: its metadata plus the handler that runs it."""

    name: str
    description: str
    input_schema: Dict[str, Any]
    handler: ToolHandler


_REGISTRY: Dict[str, ToolDefinition] = {}


def register_tool(definition: ToolDefinition) -> ToolDefinition:
    """Register (or replace) a tool definition by name.

    Registration is idempotent: re-importing a tool package replaces the entry
    keyed by ``name`` rather than appending a duplicate.
    """
    _REGISTRY[definition.name] = definition
    return definition


def mcp_tool(
    name: str,
    description: str,
    input_schema: Dict[str, Any],
) -> Callable[[ToolHandler], ToolHandler]:
    """Decorator that registers the wrapped handler as an MCP tool.

    The wrapped function is returned unchanged so it stays directly callable
    (useful for unit tests that exercise the handler without the MCP layer).
    """

    def decorator(handler: ToolHandler) -> ToolHandler:
        register_tool(
            ToolDefinition(
                name=name,
                description=description,
                input_schema=input_schema,
                handler=handler,
            )
        )
        return handler

    return decorator


def get_registered_tools() -> tuple[ToolDefinition, ...]:
    """Return all registered tool definitions in registration order."""
    return tuple(_REGISTRY.values())


def get_tool(name: str) -> ToolDefinition | None:
    """Return a registered tool definition by name, or None."""
    return _REGISTRY.get(name)


def clear_registry() -> None:
    """Remove all registered tools (intended for tests)."""
    _REGISTRY.clear()

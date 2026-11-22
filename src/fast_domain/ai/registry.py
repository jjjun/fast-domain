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

# A tool handler receives the validated argument dict and returns structured
# content (a JSON-serializable dict). Handlers may be sync or async; the server
# bridge offloads sync handlers to a worker thread so blocking DB work does not
# stall the event loop.
ToolHandler = Callable[[Dict[str, Any]], Union[Dict[str, Any], Awaitable[Dict[str, Any]]]]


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

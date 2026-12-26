"""Tool and resource registry, ``@mcp_tool`` and ``@mcp_resource``, for the ai feature.

Tool definitions register themselves into a module-level registry as an import
side effect. The ai feature imports the built-in tool package and every package
listed in ``config.ai.tool_packages`` at setup time, which triggers
registration. Resources (for example the HTML view of an MCP App that a tool
names in its ``meta``) register the same way, from the same packages. The
registry is independent of the underlying MCP library: only the server bridge
(``server.py``), the toolset entries (``entry.py``) and the stdio transport
(``stdio.py``) import ``mcp`` at module level.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from typing import Any, Awaitable, Callable, Dict, Union

# The MIME type of an MCP App view: an HTML resource a client renders in a
# sandboxed frame next to the result of a tool that names it
# (``meta={"ui": {"resourceUri": ...}}``).
MCP_APP_MIME_TYPE = "text/html;profile=mcp-app"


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
    """What a tool returns when a dict is not enough: its dict, images, meta.

    ``structured`` is the same JSON-serializable dict a handler would return
    by itself. The server bridge sends it as it sends a dict result (the JSON
    text and the structured content) and adds ``images`` after the text.
    ``meta`` is the result's ``_meta``: data for the client, for example for
    the view the tool names, that is not part of the content the model reads.
    A handler that has none of these keeps returning a dict.
    """

    structured: Dict[str, Any]
    images: tuple[ToolImage, ...] = ()
    meta: Dict[str, Any] | None = None


# A tool handler receives the validated argument dict and returns structured
# content (a JSON-serializable dict), or a ToolResult when it also returns
# images or meta. Handlers may be sync or async; the server bridge offloads
# sync handlers to a worker thread so blocking DB work does not stall the
# event loop.
ToolReturn = Union[Dict[str, Any], ToolResult]
ToolHandler = Callable[[Dict[str, Any]], Union[ToolReturn, Awaitable[ToolReturn]]]


@dataclass(frozen=True, kw_only=True)
class ToolAnnotations:
    """What a tool does to its environment: the hints of ``tools/list``.

    ``read_only_hint``: the tool does not modify its environment.
    ``destructive_hint``: it may delete or overwrite something, not only add.
    ``idempotent_hint``: calling it again with the same arguments changes
    nothing more. ``open_world_hint``: it reaches an open set of external
    entities (the web, for example) and not a closed one (this application's
    database). MCP gives the destructive and idempotent hints a meaning only
    when ``read_only_hint`` is False.

    A hint that is None is not sent, and the client assumes the MCP default:
    destructive, not idempotent, open world. ``read_only_hint`` is required,
    so that annotations never leave out what a client looks at first.

    These are hints for the client, for example to decide when it asks its
    user for a confirmation. The server enforces none of them: they replace no
    check in the handler and no authorization.
    """

    read_only_hint: bool
    destructive_hint: bool | None = None
    idempotent_hint: bool | None = None
    open_world_hint: bool | None = None

    def __post_init__(self) -> None:
        for item in fields(self):
            value = getattr(self, item.name)
            required = item.name == "read_only_hint"
            if isinstance(value, bool) or (value is None and not required):
                continue
            expected = "a bool" if required else "a bool or None"
            raise TypeError(
                f"ToolAnnotations.{item.name} must be {expected}, "
                f"got {type(value).__name__}"
            )
        if self.read_only_hint and self.destructive_hint:
            raise ValueError(
                "ToolAnnotations: read_only_hint=True contradicts destructive_hint=True"
            )


@dataclass(frozen=True)
class ToolDefinition:
    """A single MCP tool: its metadata plus the handler that runs it.

    ``meta`` is the tool's ``_meta`` in ``tools/list`` (for example
    ``{"ui": {"resourceUri": "ui://..."}}`` to name the view of an MCP App).
    ``title`` is the name a client shows to people, and ``annotations`` says
    what the tool does to its environment. Without them the tool is listed
    without a title and without annotations. A bad value is refused here, when
    the tool is defined: in ``tools/list`` it would fail the whole listing.
    """

    name: str
    description: str
    input_schema: Dict[str, Any]
    handler: ToolHandler
    meta: Dict[str, Any] | None = None
    title: str | None = field(default=None, kw_only=True)
    annotations: ToolAnnotations | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        if self.title is not None and not (
            isinstance(self.title, str) and self.title.strip()
        ):
            raise ValueError(
                f"MCP tool '{self.name}': title must be a non-empty string or None"
            )
        if self.annotations is not None and not isinstance(
            self.annotations, ToolAnnotations
        ):
            raise TypeError(
                f"MCP tool '{self.name}': annotations must be a "
                "fast_domain.ai.registry.ToolAnnotations or None, "
                f"got {type(self.annotations).__name__}"
            )


# A resource reader returns the resource's content: text (HTML, JSON...) or
# bytes. It may be sync or async; it should be cheap (the bridge does not
# offload it to a thread).
ResourceReturn = Union[str, bytes]
ResourceReader = Callable[[], Union[ResourceReturn, Awaitable[ResourceReturn]]]


@dataclass(frozen=True)
class ResourceDefinition:
    """A single MCP resource: where it is, what it is, and what reads it.

    ``meta`` is sent with the resource in ``resources/list`` and with its
    content in ``resources/read`` (an MCP App view keeps its ``ui`` settings,
    such as its content security policy, there).
    """

    uri: str
    name: str
    mime_type: str
    read: ResourceReader
    title: str | None = None
    description: str | None = None
    meta: Dict[str, Any] | None = None


_REGISTRY: Dict[str, ToolDefinition] = {}
_RESOURCES: Dict[str, ResourceDefinition] = {}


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
    *,
    meta: Dict[str, Any] | None = None,
    title: str | None = None,
    annotations: ToolAnnotations | None = None,
) -> Callable[[ToolHandler], ToolHandler]:
    """Decorator that registers the wrapped handler as an MCP tool.

    The wrapped function is returned unchanged so it stays directly callable
    (useful for unit tests that exercise the handler without the MCP layer).
    ``meta`` is the tool's ``_meta`` in ``tools/list``, ``title`` its display
    name and ``annotations`` its hints for the client (``ToolAnnotations``).
    """

    def decorator(handler: ToolHandler) -> ToolHandler:
        register_tool(
            ToolDefinition(
                name=name,
                description=description,
                input_schema=input_schema,
                handler=handler,
                meta=meta,
                title=title,
                annotations=annotations,
            )
        )
        return handler

    return decorator


def register_resource(definition: ResourceDefinition) -> ResourceDefinition:
    """Register (or replace) a resource definition by URI (idempotent)."""
    _RESOURCES[definition.uri] = definition
    return definition


def mcp_resource(
    uri: str,
    *,
    name: str,
    mime_type: str,
    title: str | None = None,
    description: str | None = None,
    meta: Dict[str, Any] | None = None,
) -> Callable[[ResourceReader], ResourceReader]:
    """Decorator that registers the wrapped function as the reader of a resource.

    The function takes no argument and returns the content (``str`` or
    ``bytes``). It is returned unchanged.
    """

    def decorator(read: ResourceReader) -> ResourceReader:
        register_resource(
            ResourceDefinition(
                uri=uri,
                name=name,
                mime_type=mime_type,
                read=read,
                title=title,
                description=description,
                meta=meta,
            )
        )
        return read

    return decorator


def get_registered_tools() -> tuple[ToolDefinition, ...]:
    """Return all registered tool definitions in registration order."""
    return tuple(_REGISTRY.values())


def get_tool(name: str) -> ToolDefinition | None:
    """Return a registered tool definition by name, or None."""
    return _REGISTRY.get(name)


def get_registered_resources() -> tuple[ResourceDefinition, ...]:
    """Return all registered resource definitions in registration order."""
    return tuple(_RESOURCES.values())


def get_resource(uri: str) -> ResourceDefinition | None:
    """Return a registered resource definition by URI, or None."""
    return _RESOURCES.get(uri)


def clear_registry() -> None:
    """Remove all registered tools and resources (intended for tests)."""
    _REGISTRY.clear()
    _RESOURCES.clear()

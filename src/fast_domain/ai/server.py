"""MCP server construction and the streamable HTTP app of the default mount.

Only this module, ``entry.py`` (servers built from toolsets) and ``stdio.py``
(the SDK's stdio transport) depend on the ``mcp`` library. It bridges the
library-agnostic tool registry (``registry.py``) to a low-level MCP ``Server``
and builds the in-process streamable HTTP ASGI app and lifespan of the default
mount (``create_default_mount``). The mount is registered and started like an
extra mount by ``fast_domain.ai.api.mounts``, which also answers ``503`` while
its lifespan is not running; this module keeps no state between application
starts and sends no HTTP responses of its own.
"""

from __future__ import annotations

import base64
import contextlib
import datetime as _dt
import inspect
import json
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import anyio
import jsonschema
import mcp.types as mcp_types
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.shared.exceptions import MCPError

from fast_domain import get_fast_domain_logger
from fast_domain.ai.config import TOOL_RESULT_TEXT_COMPACT
from fast_domain.ai.factories import call_factory
from fast_domain.ai.registry import (
    ToolAnnotations,
    ToolDefinition,
    ToolImage,
    ToolResult,
    get_registered_resources,
    get_registered_tools,
    get_resource,
    get_tool,
)

MCP_SERVER_NAME = "fast-domain-ai"
_logger = get_fast_domain_logger(__name__)

# The images a tool may return (ToolImage.mime_type).
TOOL_IMAGE_MIME_TYPES = frozenset({"image/jpeg", "image/png", "image/gif", "image/webp"})


def _json_default(obj: Any) -> Any:
    """Coerce non-JSON-native values returned by tools into serializable forms.

    Tool handlers delegate to existing serializers such as ``TaskLog.to_dict()``,
    which return live ``datetime`` objects. The MCP SDK serializes tool results
    to JSON, so those must be reduced to JSON-native types here rather than in
    every tool (this also covers downstream tool packages uniformly).
    """
    if isinstance(obj, (_dt.datetime, _dt.date, _dt.time)):
        return obj.isoformat()
    if isinstance(obj, _dt.timedelta):
        return obj.total_seconds()
    if isinstance(obj, Decimal):
        return float(obj)
    return str(obj)


def _to_json_safe(result: Any) -> Any:
    """Round-trip a tool result so it contains only JSON-native types."""
    return json.loads(json.dumps(result, default=_json_default))


class _ImageRefused(Exception):
    """Images of a tool result that are not sent; the text is the tool error."""


def _image_contents(
    images: Any,
) -> list[mcp_types.TextContent | mcp_types.ImageContent]:
    """The content items of a tool result's images, each after its caption.

    Raises ``_ImageRefused`` for what is not an image of a supported type and
    for images that together are larger than ``config.ai.tool_image_max_bytes``.
    The bytes of an image are never put in an error text or a log line.
    """
    try:
        images = tuple(images)
    except TypeError:
        raise _ImageRefused("Invalid image content from tool") from None
    for image in images:
        valid = (
            isinstance(image, ToolImage)
            and isinstance(image.data, (bytes, bytearray))
            and len(image.data) > 0
            and isinstance(image.mime_type, str)
            and (image.caption is None or isinstance(image.caption, str))
        )
        if not valid:
            raise _ImageRefused("Invalid image content from tool")
        if image.mime_type not in TOOL_IMAGE_MIME_TYPES:
            raise _ImageRefused(f"Unsupported image type from tool: {image.mime_type}")
    if not images:
        return []

    from fast_domain.config import config

    limit = config.ai.tool_image_max_bytes
    total = sum(len(image.data) for image in images)
    if total > limit:
        raise _ImageRefused(
            f"Image content too large from tool: {total} bytes (limit {limit})"
        )
    contents: list[mcp_types.TextContent | mcp_types.ImageContent] = []
    for image in images:
        if image.caption:
            contents.append(mcp_types.TextContent(type="text", text=image.caption))
        contents.append(
            mcp_types.ImageContent(
                type="image",
                data=base64.b64encode(image.data).decode("ascii"),
                mime_type=image.mime_type,
            )
        )
    return contents


def _result_text(result: dict[str, Any]) -> str:
    """The JSON text of a dict result, as ``config.ai.tool_result_text`` says.

    Indented with non-ASCII escaped by default (what the 1.x SDK produced), or
    compact with the characters kept. Either way it parses to the structured
    content.
    """
    from fast_domain.config import config

    if config.ai.tool_result_text == TOOL_RESULT_TEXT_COMPACT:
        return json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    return json.dumps(result, indent=2)


def error_result(message: str) -> mcp_types.CallToolResult:
    """Build a tool error result carrying a single text content."""
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=message)],
        is_error=True,
    )


def sdk_annotations(
    annotations: ToolAnnotations | None,
) -> mcp_types.ToolAnnotations | None:
    """The annotations of a tool as the SDK's type.

    None stays None: an empty SDK object would be sent as ``"annotations": {}``.
    """
    if annotations is None:
        return None
    return mcp_types.ToolAnnotations(
        read_only_hint=annotations.read_only_hint,
        destructive_hint=annotations.destructive_hint,
        idempotent_hint=annotations.idempotent_hint,
        open_world_hint=annotations.open_world_hint,
    )


def listed_tool(definition: ToolDefinition) -> mcp_types.Tool:
    """How ``tools/list`` shows a tool with a handwritten input schema."""
    return mcp_types.Tool(
        name=definition.name,
        title=definition.title,
        description=definition.description,
        input_schema=definition.input_schema,
        annotations=sdk_annotations(definition.annotations),
        _meta=definition.meta,
    )


async def _list_tools(
    ctx: ServerRequestContext[Any],
    params: mcp_types.PaginatedRequestParams | None,
) -> mcp_types.ListToolsResult:
    """Answer ``tools/list`` with every registered tool on a single page."""
    return mcp_types.ListToolsResult(
        tools=[listed_tool(definition) for definition in get_registered_tools()]
    )


async def _call_tool(
    ctx: ServerRequestContext[Any],
    params: mcp_types.CallToolRequestParams,
) -> mcp_types.CallToolResult:
    """Answer ``tools/call`` from the live tool registry."""
    definition = get_tool(params.name)
    if definition is None:
        return error_result(f"Unknown tool: {params.name}")
    return await run_definition(definition, params.arguments or {})


async def run_definition(
    definition: ToolDefinition,
    arguments: dict[str, Any],
    exception_text: Callable[[Exception], str] = str,
) -> mcp_types.CallToolResult:
    """Validate ``arguments``, run the handler of ``definition`` and answer.

    The 2.x SDK neither validates arguments against ``inputSchema`` nor turns a
    handler exception into an error result, so both happen here. That keeps the
    registry contract ("a tool handler receives the validated argument dict")
    and the error texts the same as the 1.x SDK produced. ``exception_text``
    gives the text of the error result for an exception: its own by default.

    A handler returns a dict, or a ``ToolResult`` when it also returns images
    or meta: its dict is answered exactly as a dict result is, the images follow
    the JSON text (``_image_contents``), and its meta (made JSON-safe) is the
    result's ``_meta``.
    """
    try:
        jsonschema.validate(instance=arguments, schema=definition.input_schema)
    except jsonschema.ValidationError as exc:
        return error_result(f"Input validation error: {exc.message}")
    except Exception as exc:
        return error_result(exception_text(exc))

    try:
        handler = definition.handler
        if inspect.iscoroutinefunction(handler):
            result = await handler(arguments)
        else:
            # Offload sync handlers (blocking DB work) to a worker thread.
            result = await anyio.to_thread.run_sync(handler, arguments)
        images: Any = ()
        meta: Any = None
        if isinstance(result, ToolResult):
            result, images, meta = result.structured, result.images, result.meta
        result = _to_json_safe(result)
        meta = None if meta is None else _to_json_safe(meta)
    except Exception as exc:
        return error_result(exception_text(exc))

    if not isinstance(result, dict):
        return error_result(
            f"Unexpected return type from tool: {type(result).__name__}"
        )
    if meta is not None and not isinstance(meta, dict):
        return error_result(f"Unexpected meta from tool: {type(meta).__name__}")
    try:
        image_contents = _image_contents(images)
    except _ImageRefused as exc:
        return error_result(str(exc))
    return mcp_types.CallToolResult(
        content=[
            mcp_types.TextContent(type="text", text=_result_text(result)),
            *image_contents,
        ],
        structured_content=result,
        is_error=False,
        _meta=meta,
    )


async def _list_resources(
    ctx: ServerRequestContext[Any],
    params: mcp_types.PaginatedRequestParams | None,
) -> mcp_types.ListResourcesResult:
    """Answer ``resources/list`` with every registered resource on one page."""
    return mcp_types.ListResourcesResult(
        resources=[
            mcp_types.Resource(
                uri=definition.uri,
                name=definition.name,
                title=definition.title,
                description=definition.description,
                mime_type=definition.mime_type,
                _meta=definition.meta,
            )
            for definition in get_registered_resources()
        ]
    )


async def _read_resource(
    ctx: ServerRequestContext[Any],
    params: mcp_types.ReadResourceRequestParams,
) -> mcp_types.ReadResourceResult:
    """Answer ``resources/read`` from the live resource registry.

    The content carries the resource's MIME type and ``meta``, as in the
    listing. An unknown URI is an invalid-params error; a reader that fails or
    returns neither text nor bytes is an internal error whose message names
    only the URI (the exception goes to the log).
    """
    uri = str(params.uri)
    definition = get_resource(uri)
    if definition is None:
        raise MCPError(code=mcp_types.INVALID_PARAMS, message=f"Unknown resource: {uri}")
    try:
        content = definition.read()
        if inspect.isawaitable(content):
            content = await content
    except Exception:
        _logger.exception("MCP resource reader failed: %s", uri)
        content = None
    if isinstance(content, str):
        contents = mcp_types.TextResourceContents(
            uri=uri, text=content, mime_type=definition.mime_type, _meta=definition.meta
        )
    elif isinstance(content, (bytes, bytearray)):
        contents = mcp_types.BlobResourceContents(
            uri=uri,
            blob=base64.b64encode(bytes(content)).decode("ascii"),
            mime_type=definition.mime_type,
            _meta=definition.meta,
        )
    else:
        raise MCPError(
            code=mcp_types.INTERNAL_ERROR, message=f"Failed to read resource: {uri}"
        )
    return mcp_types.ReadResourceResult(contents=[contents])


def build_mcp_server() -> Server:
    """Build a low-level MCP server whose handlers read the live tool registry.

    It carries ``config.ai.instructions`` (None by default: no instructions).
    It answers ``resources/list`` and ``resources/read`` only when resources
    are registered when it is built (the ai feature registers them with the
    tools, before it builds the server); without them it offers no resources,
    as before.
    """
    from fast_domain.config import config

    resources = bool(get_registered_resources())
    return Server(
        MCP_SERVER_NAME,
        instructions=config.ai.instructions,
        on_list_tools=_list_tools,
        on_call_tool=_call_tool,
        on_list_resources=_list_resources if resources else None,
        on_read_resource=_read_resource if resources else None,
    )


# The setting that registers the tools of each built-in tool module.
_BUILTIN_TOOL_SETTINGS = {
    "fast_domain.ai.tools.task_logs": "config.ai.expose_builtin_task_log_tools",
    "fast_domain.ai.tools.error_logs": "config.ai.expose_builtin_error_log_tools",
}


def _refuse_unserved_registrations() -> None:
    """Fail when ``@mcp_tool`` or ``@mcp_resource`` registered something.

    With ``config.ai.server_factory`` the default server has only what the
    factory put in it, so a tool or a resource in the registry is a forgotten
    one: no client would ever see it.
    """
    unserved: list[str] = []
    for definition in get_registered_tools():
        setting = _BUILTIN_TOOL_SETTINGS.get(
            getattr(definition.handler, "__module__", None)
        )
        hint = f" (built-in: set {setting} = False)" if setting else ""
        unserved.append(f"tool {definition.name!r}{hint}")
    unserved += [
        f"resource {definition.uri!r}" for definition in get_registered_resources()
    ]
    if unserved:
        raise RuntimeError(
            "config.ai.server_factory is set, so the default server does not "
            "serve what @mcp_tool and @mcp_resource registered; register it in a "
            "Toolset that the factory serves: " + ", ".join(unserved)
        )


def _apply_instructions(server: Server, instructions: str | None) -> None:
    """Put ``config.ai.instructions`` in a server that the factory built.

    The setting stays the instructions of the default server, whoever builds it.
    A factory that sets other ones is refused: one of the two would be dropped.
    """
    if instructions is None or server.instructions == instructions:
        return
    if server.instructions is not None:
        raise RuntimeError(
            "config.ai.instructions differs from the instructions of the server "
            "that config.ai.server_factory built; set only one of them"
        )
    server.instructions = instructions


def build_default_server() -> Server:
    """Build the server of the default mount and of the stdio entry point.

    It is ``build_mcp_server()``, or what ``config.ai.server_factory`` returns
    when that is set. Every start builds a new one. Raises ``RuntimeError`` when
    the factory cannot be used or leaves registered tools without a mount.
    """
    from fast_domain.config import config

    if config.ai.server_factory is None:
        return build_mcp_server()
    setting = "config.ai.server_factory"
    server = call_factory(config.ai.server_factory, setting=setting)
    if not isinstance(server, Server):
        raise RuntimeError(
            f"{setting} {config.ai.server_factory!r} must return the low-level "
            "mcp Server that fast_domain.ai.entry.build_server returns, got "
            f"{type(server).__name__}"
        )
    # After the call: the factory may import the modules that register.
    _refuse_unserved_registrations()
    _apply_instructions(server, config.ai.instructions)
    return server


def serve_over_http(
    server: Server,
) -> tuple[Any, contextlib.AbstractAsyncContextManager[None]]:
    """The ASGI app and the lifespan that serve ``server`` at one mount.

    The pair has the shape that the ``app_factory`` of an extra mount returns.
    Stateless, with JSON responses and without Host checks (the guard of the
    mount authenticates every request). The pair serves one application start:
    a StreamableHTTPSessionManager can only be ``run()`` once.
    """
    manager = StreamableHTTPSessionManager(
        app=server, json_response=True, stateless=True
    )
    return manager.handle_request, manager.run()


def create_default_mount() -> tuple[Any, contextlib.AbstractAsyncContextManager[None]]:
    """Build the ASGI app and the lifespan of the default MCP mount.

    Every application start calls this again and gets a fresh server and a fresh
    session manager.
    """
    return serve_over_http(build_default_server())

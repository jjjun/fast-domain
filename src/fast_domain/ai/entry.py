"""MCP servers built from toolsets: what one mount serves, and its connections.

An entry is the MCP server of one mount. ``build_server`` puts the toolsets of
its ``Part`` list (``fast_domain.ai.toolset``) into one low-level ``Server``, and
``build_entry`` returns the pair that ``McpMount.app_factory`` returns. The
factory of ``config.ai.server_factory`` returns ``build_server(...)``.

Tools with a handwritten ``input_schema`` are listed and run by the functions
that serve ``@mcp_tool`` (``server.py``). Typed tools and resources are given to
an ``MCPServer`` of the SDK, one per part, which makes the schemas, validates the
arguments and passes the ``Context``; only its public methods are used. An
argument that a typed tool does not have, which the SDK drops, is refused here.

Every entry keeps its own state (connections, SDK servers), so the entries that
serve one toolset share nothing but its definitions.
"""

from __future__ import annotations

import base64
import inspect
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import (
    AbstractAsyncContextManager,
    AbstractContextManager,
    AsyncExitStack,
    asynccontextmanager,
    nullcontext,
)
from dataclasses import dataclass, replace
from typing import Any

import mcp.types as mcp_types
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel import Server
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import (
    ResourceError,
    ResourceNotFoundError,
    ToolError,
    UnexpectedResourceError,
    UnexpectedToolError,
)
from mcp.server.request_state import RequestStateBoundary, RequestStateSecurity
from mcp.server.subscriptions import InMemorySubscriptionBus
from mcp.shared.exceptions import MCPError
from mcp.shared.uri_template import UriTemplate
from mcp.types.methods import validate_server_result
from mcp.types.version import LATEST_HANDSHAKE_VERSION, LATEST_MODERN_VERSION
from pydantic import ValidationError

from fast_domain import get_fast_domain_logger
from fast_domain.ai.registry import ToolAnnotations, ToolDefinition
from fast_domain.ai.server import (
    error_result,
    listed_tool,
    run_definition,
    sdk_annotations,
    serve_over_http,
)
from fast_domain.ai.toolset import Toolset, ToolsetTool, TypedTool

_logger = get_fast_domain_logger(__name__)

# How much of a name that a caller made up goes to the log.
_LOGGED_NAME_CHARS = 100
# How many of the unknown arguments of one call are reported and logged.
_REPORTED_UNKNOWN_ARGUMENTS = 20


@dataclass(frozen=True, eq=False)
class Part:
    """One toolset of an entry, and how this entry serves it.

    - ``connect``: returns an async context manager that provides the
      ``connection`` of the toolset. It is entered once when the entry starts,
      kept while the entry runs and left when it stops. Every caller of the
      entry shares the value.
    - ``only``: the names of the tools to serve, in the order to list them. None:
      all of them, in registration order. With names, a resource is served only
      when one of these tools names it (``meta={"ui": {"resourceUri": ...}}``),
      and a template only when it matches such a URI (earlier versions of the
      view). The rest of the toolset is not in the entry at all: a tool that
      reads another resource with ``ctx.read_resource`` fails too.
    - ``around``: returns a plain context manager that is held around each tool
      call and each resource read of this part (to mark log records, for
      example). It runs on the event loop, so it must not block, and it must let
      an exception through (clean up in ``finally``). The ``MCPError`` of a typed
      tool and every failure of a resource pass through it on their way to the
      client; the other failures of a tool are answered inside it.
    """

    toolset: Toolset
    connect: Callable[[], AbstractAsyncContextManager[Any]] | None = None
    only: Sequence[str] | None = None
    around: Callable[[], AbstractContextManager[Any]] | None = None


class _ServedPart:
    """A part inside one server: its tools and resources, ready to answer."""

    def __init__(self, name: str, entry: str, part: Part) -> None:
        self.entry = entry
        self.toolset = part.toolset
        self._label = f"{entry}: toolset {part.toolset.name!r}"
        self._connect = self._checked_connect(part)
        if part.around is not None:
            self._check_maker("around", part.around)
        self._around = part.around or nullcontext
        self.tools = self._chosen_tools(part.only)
        self.uris, self.templates = self._chosen_resources(part.only)
        if not self.tools and not self.uris and not self.templates:
            raise RuntimeError(
                f"{self._label} serves no tool and no resource; is the module that "
                "registers them imported, and does it use the toolset's decorators?"
            )
        self._check_listing()
        # Nobody listens on the bus (an entry does not offer subscriptions); it
        # is here so that the ctx.notify_* methods of a tool do not fail.
        self._bus = InMemorySubscriptionBus()
        self._sdk = self._build_sdk_server(name)
        self._schemas: dict[str, dict[str, Any]] | None = None

    # --- checks and choices when the server is built ---------------------------

    def _checked_connect(self, part: Part) -> Any:
        needed = self.toolset.connection
        if needed is not None and part.connect is None:
            raise RuntimeError(
                f"{self._label} needs a connection ({needed.__name__}); give its "
                "Part a connect"
            )
        if needed is None and part.connect is not None:
            raise RuntimeError(
                f"{self._label} has no connection, but its Part has a connect"
            )
        if part.connect is not None:
            self._check_maker("connect", part.connect)
        return part.connect

    def _check_maker(self, option: str, maker: Any) -> None:
        """Refuse a context manager in the place of the function that makes one.

        It could be entered only once, and most of them are callable too, so the
        mistake would show at the first call at the earliest.
        """
        given = type(maker)
        if hasattr(given, "__enter__") or hasattr(given, "__aenter__"):
            raise RuntimeError(
                f"{self._label}: {option} must be the function that makes the "
                f"context manager, not a context manager ({given.__name__})"
            )
        if not callable(maker):
            raise RuntimeError(
                f"{self._label}: {option} must be a function that makes a context "
                f"manager, got {given.__name__}"
            )

    def _chosen_tools(self, only: Sequence[str] | None) -> dict[str, ToolsetTool]:
        registered = self.toolset.tools
        if only is None:
            return dict(registered)
        # A string is a sequence of one-letter names, and a set has no order.
        if isinstance(only, str) or not isinstance(only, Sequence):
            raise RuntimeError(
                f"{self._label}: only must be a list of tool names, got {only!r}"
            )
        missing = [name for name in only if name not in registered]
        if missing:
            raise RuntimeError(
                f"{self._label} has no tool named "
                + ", ".join(repr(name) for name in missing)
            )
        return {name: registered[name] for name in only}

    def _chosen_resources(
        self, only: Sequence[str] | None
    ) -> tuple[list[str], dict[str, UriTemplate]]:
        """The URIs and the templates to serve, in registration order."""
        uris: list[str] = []
        templates: dict[str, UriTemplate] = {}
        for uri in self.toolset.resources:
            # The SDK's rule: a URI with variables is a template.
            try:
                template = UriTemplate.parse(uri)
            except Exception as exc:
                raise RuntimeError(
                    f"{self._label}: resource {uri!r} cannot be served: "
                    f"{type(exc).__name__}: {exc}"
                ) from exc
            if template.variable_names:
                templates[uri] = template
            else:
                uris.append(uri)
        if only is None:
            return uris, templates
        views = {_view_uri(tool) for tool in self.tools.values()} - {None}
        return (
            [uri for uri in uris if uri in views],
            {
                uri: template
                for uri, template in templates.items()
                if any(template.match(view) is not None for view in views)
            },
        )

    def _check_listing(self) -> None:
        """Fail when a handwritten definition would break ``tools/list``.

        The SDK checks an answer as a whole when it is sent, so one bad tool
        would leave the client without any tool of the entry. The schema of a
        typed tool is not checked: the SDK makes it.
        """
        for name, tool in self.tools.items():
            if not isinstance(tool, ToolDefinition):
                continue
            try:
                listing = mcp_types.ListToolsResult(tools=[listed_tool(tool)])
                sent = listing.model_dump(by_alias=True, mode="json", exclude_none=True)
                for version in (LATEST_HANDSHAKE_VERSION, LATEST_MODERN_VERSION):
                    validate_server_result("tools/list", version, sent)
            except Exception as exc:
                raise RuntimeError(
                    f"{self._label}: tool {name!r} cannot be listed: "
                    f"{type(exc).__name__}: {exc}"
                ) from exc

    def _build_sdk_server(self, name: str) -> MCPServer | None:
        """The SDK's server with the typed tools and the resources to serve.

        Only those: it answers a read by itself, so a resource that this entry
        does not offer would be read through a template that matches its URI.
        None when there are none. (The SDK configures the root logger when it
        makes an ``MCPServer`` in a process that has not configured it.)
        """
        typed = [tool for tool in self.tools.values() if isinstance(tool, TypedTool)]
        resources = [
            resource
            for uri, resource in self.toolset.resources.items()
            if uri in self.uris or uri in self.templates
        ]
        if not typed and not resources:
            return None
        sdk: MCPServer = MCPServer(name, subscriptions=self._bus)
        for tool in typed:
            annotations = tool.annotations
            if isinstance(annotations, ToolAnnotations):
                annotations = sdk_annotations(annotations)
            try:
                sdk.add_tool(
                    tool.function,
                    name=tool.name,
                    title=tool.title,
                    description=tool.description,
                    annotations=annotations,
                    meta=tool.meta,
                )
            except Exception as exc:
                raise RuntimeError(
                    f"{self._label}: tool {tool.name!r} cannot be served: "
                    f"{type(exc).__name__}: {exc}"
                ) from exc
        for resource in resources:
            try:
                sdk.resource(
                    resource.uri,
                    name=resource.name,
                    title=resource.title,
                    description=resource.description,
                    mime_type=resource.mime_type,
                    meta=resource.meta,
                )(resource.function)
            except Exception as exc:
                raise RuntimeError(
                    f"{self._label}: resource {resource.uri!r} cannot be served: "
                    f"{type(exc).__name__}: {exc}"
                ) from exc
        return sdk

    # --- while the entry runs --------------------------------------------------

    async def connect(self, stack: AsyncExitStack) -> Any:
        """Open the connection of the part on ``stack`` and return it."""
        needed = self.toolset.connection
        if needed is None:
            return None
        manager = self._connect()
        if not hasattr(type(manager), "__aenter__"):
            if inspect.iscoroutine(manager):
                manager.close()
            raise RuntimeError(
                f"{self._label}: connect must return an async context manager, got "
                f"{type(manager).__name__} (is @asynccontextmanager missing?)"
            )
        value = await stack.enter_async_context(manager)
        if not isinstance(value, needed):
            raise RuntimeError(
                f"{self._label} needs a connection of type {needed.__name__}, but "
                f"connect provided {type(value).__name__}"
            )
        return value

    async def listed_tools(self) -> list[mcp_types.Tool]:
        typed = {tool.name: tool for tool in await self._from_sdk("list_tools")}
        return [
            listed_tool(tool) if isinstance(tool, ToolDefinition) else typed[name]
            for name, tool in self.tools.items()
        ]

    async def listed_resources(self) -> list[mcp_types.Resource]:
        return [
            _without_empty_description(resource)
            for resource in await self._from_sdk("list_resources")
        ]

    async def listed_templates(self) -> list[mcp_types.ResourceTemplate]:
        return [
            _without_empty_description(template)
            for template in await self._from_sdk("list_resource_templates")
        ]

    async def _from_sdk(self, listing: str) -> list[Any]:
        return [] if self._sdk is None else await getattr(self._sdk, listing)()

    async def call(
        self, ctx: ServerRequestContext[Any], params: mcp_types.CallToolRequestParams
    ) -> mcp_types.CallToolResult | mcp_types.InputRequiredResult:
        """Answer ``tools/call`` for a tool of this part."""
        tool = self.tools[params.name]
        try:
            with self._around():
                if isinstance(tool, ToolDefinition):
                    return await run_definition(
                        tool,
                        params.arguments or {},
                        lambda exc: self._exception_text(params.name, exc),
                    )
                return await self._call_typed(ctx, params)
        except MCPError:
            raise
        except Exception:
            # ``around`` or ``argument_errors`` failed. Left to the SDK, the text
            # of the exception would reach the client.
            return error_result(self._log_tool_crash(params.name))

    def _exception_text(self, name: str, exc: Exception) -> str:
        """The error text for an exception of a tool with an ``input_schema``."""
        if isinstance(exc, self.toolset.shown_errors):
            return str(exc)
        return self._log_tool_crash(name)

    def _log_tool_crash(self, name: str) -> str:
        """Log the exception being handled; return the SDK's text for a crash."""
        _logger.exception(
            "%s: tool %r raised an unexpected exception", self.entry, name
        )
        return f"Error executing tool {name}"

    async def _call_typed(
        self, ctx: ServerRequestContext[Any], params: mcp_types.CallToolRequestParams
    ) -> mcp_types.CallToolResult | mcp_types.InputRequiredResult:
        """Run a typed tool; turn its errors into results as ``MCPServer`` does."""
        name, arguments = params.name, params.arguments or {}
        invalid = await self._unknown_arguments(name, arguments)
        if invalid is not None:
            return self._refuse_arguments(
                name, invalid, f"Error executing tool {name}: {invalid}"
            )
        try:
            return await self._sdk.call_tool(
                name, arguments, self._context(ctx, params)
            )
        except UnexpectedToolError as exc:
            self._log_tool_crash(name)
            return error_result(str(exc))
        except ToolError as exc:
            invalid = exc.__cause__
            if not isinstance(invalid, ValidationError):
                # Without the text: it is written for the caller, and quotes
                # the data that the caller works with.
                _logger.info("%s: tool %r failed", self.entry, name)
                return error_result(str(exc))
            return self._refuse_arguments(name, invalid, str(exc))

    async def _unknown_arguments(
        self, name: str, arguments: dict[str, Any]
    ) -> ValidationError | None:
        """The error for arguments that the listing of a typed tool does not have.

        The SDK drops them, so a caller that misspells a filter would take the
        unfiltered answer for the filtered one. The error is the one of pydantic
        for a model that forbids extra fields. It also names the required
        arguments that are missing: one of them may be the name that was meant.
        """
        if self._schemas is None:
            self._schemas = {
                tool.name: tool.input_schema
                for tool in await self._from_sdk("list_tools")
            }
        schema = self._schemas[name]
        known = schema.get("properties", {})
        unknown = [argument for argument in arguments if argument not in known]
        if not unknown:
            return None
        missing = [a for a in schema.get("required", ()) if a not in arguments]
        return ValidationError.from_exception_data(
            f"{self.tools[name].function.__name__}Arguments",
            [{"type": "missing", "loc": (a,), "input": arguments} for a in missing]
            + [
                {"type": "extra_forbidden", "loc": (a,), "input": arguments[a]}
                for a in unknown[:_REPORTED_UNKNOWN_ARGUMENTS]
            ],
        )

    def _refuse_arguments(
        self, name: str, invalid: ValidationError, sdk_text: str
    ) -> mcp_types.CallToolResult:
        """Log and answer a call whose arguments do not fit the signature."""
        # The names of the arguments only: the rejected values are the caller's
        # data, and so are the keys of a dict further down in ``loc``. The caller
        # makes up the name of an unknown argument, so it is cut.
        fields = {str(e["loc"][0])[:_LOGGED_NAME_CHARS] for e in invalid.errors()}
        _logger.info(
            "%s: tool %r rejected arguments: %r",
            self.entry,
            name,
            sorted(fields),
        )
        if self.toolset.argument_errors is None:
            return error_result(sdk_text)
        return error_result(self.toolset.argument_errors(name, invalid))

    async def read(
        self,
        ctx: ServerRequestContext[Any],
        params: mcp_types.ReadResourceRequestParams,
        registered: str,
    ) -> mcp_types.ReadResourceResult | mcp_types.InputRequiredResult:
        """Answer ``resources/read`` for a resource or a template of this part.

        ``registered`` is its URI in the toolset. The log names that one: the
        variables of a template are the caller's data.
        """
        uri = str(params.uri)
        try:
            with self._around():
                return await self._read(ctx, params, uri, registered)
        except MCPError:
            raise
        except Exception as exc:
            # ``around`` failed; see ``call``.
            self._log_resource_crash(registered, exc)
            raise _resource_error(
                mcp_types.INTERNAL_ERROR, f"Error reading resource {uri}", uri
            ) from None

    def _log_resource_crash(self, registered: str, exc: BaseException) -> None:
        _logger.error(
            "%s: resource %r raised an unexpected exception",
            self.entry,
            registered,
            exc_info=exc,
        )

    async def _read(
        self,
        ctx: ServerRequestContext[Any],
        params: mcp_types.ReadResourceRequestParams,
        uri: str,
        registered: str,
    ) -> mcp_types.ReadResourceResult | mcp_types.InputRequiredResult:
        """Read through the SDK; turn its errors into the errors ``MCPServer`` sends."""
        try:
            found = await self._sdk.read_resource(uri, self._context(ctx, params))
        except ResourceError as exc:
            if isinstance(exc, UnexpectedResourceError):
                # The original exception: the text of the SDK's quotes the URI.
                self._log_resource_crash(registered, exc.__cause__ or exc)
            else:
                _logger.info("%s: resource %r failed", self.entry, registered)
            code = (
                mcp_types.INVALID_PARAMS
                if isinstance(exc, ResourceNotFoundError)
                else mcp_types.INTERNAL_ERROR
            )
            raise _resource_error(code, str(exc), uri) from None
        if isinstance(found, mcp_types.InputRequiredResult):
            return found
        return mcp_types.ReadResourceResult(
            contents=[
                mcp_types.BlobResourceContents(
                    uri=uri,
                    blob=base64.b64encode(item.content).decode("ascii"),
                    mime_type=item.mime_type or "application/octet-stream",
                    _meta=item.meta,
                )
                if isinstance(item.content, bytes)
                else mcp_types.TextResourceContents(
                    uri=uri,
                    text=item.content,
                    mime_type=item.mime_type or "text/plain",
                    _meta=item.meta,
                )
                for item in found
            ]
        )

    def _context(self, ctx: ServerRequestContext[Any], params: Any) -> Context:
        return Context(
            request_context=ctx,
            mcp_server=self._sdk,
            input_params=params,
            subscriptions=self._bus,
        )


def _view_uri(tool: ToolsetTool) -> str | None:
    """The URI of the MCP App view that a tool names in its ``meta``."""
    ui = (tool.meta or {}).get("ui")
    uri = ui.get("resourceUri") if isinstance(ui, dict) else None
    return uri if isinstance(uri, str) else None


def _without_empty_description(listed: Any) -> Any:
    """Drop the empty description that the SDK lists for a missing one."""
    if listed.description:
        return listed
    return listed.model_copy(update={"description": None})


def _resource_error(code: int, message: str, uri: str) -> MCPError:
    return MCPError(code=code, message=message, data={"uri": uri})


def _entry_label(name: str, title: str | None) -> str:
    """How errors and log lines name an entry.

    With the title: entries of one application may share a name (two shops with
    the same tools) and differ in the title.
    """
    return f"MCP entry {name!r}" + ("" if title is None else f" ({title!r})")


def _refuse_overlaps(entry: str, parts: Sequence[_ServedPart]) -> None:
    """Fail when two parts serve one tool name or one resource URI."""
    owners: dict[tuple[str, str], _ServedPart] = {}
    for part in parts:
        served = [("tools are named", tool) for tool in part.tools]
        served += [
            ("resources have the URI", uri) for uri in [*part.uris, *part.templates]
        ]
        for key in served:
            owner = owners.setdefault(key, part)
            if owner is not part:
                what, value = key
                raise RuntimeError(
                    f"{entry}: two {what} {value!r} (toolsets "
                    f"{owner.toolset.name!r} and {part.toolset.name!r})"
                )


def build_server(
    name: str,
    parts: Sequence[Part],
    *,
    title: str | None = None,
    icons: Sequence[mcp_types.Icon] | None = None,
    instructions: str | None = None,
) -> Server:
    """Build the low-level MCP server of one entry from its parts.

    ``name``, ``title``, ``icons`` and ``instructions`` are what the server tells
    a client about itself; error messages and log lines start with ``name`` and
    ``title``. The tools are listed in the order of ``parts``. Resources and
    templates are offered only when a part serves some.

    Raises ``RuntimeError`` naming the entry and the toolset when there is no
    part; a part serves nothing; a connection is needed without a ``connect``, or
    the other way round; ``connect`` or ``around`` is not a function; ``only``
    names a tool the toolset does not have; a tool cannot be listed, or the SDK
    refuses a typed tool or a resource; or two parts serve one tool name or one
    URI. The lifespan of the server opens the connections, in the order of
    ``parts``, and raises when ``connect`` returns no async context manager or
    provides another type.
    """
    entry = _entry_label(name, title)
    served = [_ServedPart(name, entry, part) for part in parts]
    if not served:
        raise RuntimeError(f"{entry} has no part, so it would serve nothing")
    _refuse_overlaps(entry, served)

    tool_owner = {tool: i for i, part in enumerate(served) for tool in part.tools}
    uri_owner = {uri: i for i, part in enumerate(served) for uri in part.uris}
    templates = [
        (template, i)
        for i, part in enumerate(served)
        for template in part.templates.values()
    ]

    @asynccontextmanager
    async def lifespan(_server: Server) -> AsyncIterator[tuple[Any, ...]]:
        async with AsyncExitStack() as stack:
            yield tuple([await part.connect(stack) for part in served])

    def own_context(ctx: ServerRequestContext[Any], i: int) -> ServerRequestContext:
        """``ctx`` with the connection of part ``i`` only."""
        return replace(ctx, lifespan_context=ctx.lifespan_context[i])

    async def list_tools(
        ctx: ServerRequestContext[Any], params: Any
    ) -> mcp_types.ListToolsResult:
        return mcp_types.ListToolsResult(
            tools=[tool for part in served for tool in await part.listed_tools()]
        )

    async def call_tool(
        ctx: ServerRequestContext[Any], params: mcp_types.CallToolRequestParams
    ) -> mcp_types.CallToolResult | mcp_types.InputRequiredResult:
        owner = tool_owner.get(params.name)
        if owner is None:
            _logger.info("%s: unknown tool %r", entry, params.name[:_LOGGED_NAME_CHARS])
            return error_result(f"Unknown tool: {params.name}")
        return await served[owner].call(own_context(ctx, owner), params)

    async def list_resources(
        ctx: ServerRequestContext[Any], params: Any
    ) -> mcp_types.ListResourcesResult:
        return mcp_types.ListResourcesResult(
            resources=[r for part in served for r in await part.listed_resources()]
        )

    async def list_templates(
        ctx: ServerRequestContext[Any], params: Any
    ) -> mcp_types.ListResourceTemplatesResult:
        return mcp_types.ListResourceTemplatesResult(
            resource_templates=[
                template
                for part in served
                for template in await part.listed_templates()
            ]
        )

    async def read_resource(
        ctx: ServerRequestContext[Any], params: mcp_types.ReadResourceRequestParams
    ) -> mcp_types.ReadResourceResult | mcp_types.InputRequiredResult:
        # As within one MCPServer: an exact URI first, then the first template
        # that matches. The part that owns it answers, also with "not found".
        uri = str(params.uri)
        registered, owner = uri, uri_owner.get(uri)
        if owner is None:
            registered, owner = next(
                ((str(t), i) for t, i in templates if t.match(uri) is not None),
                (uri, None),
            )
        if owner is None:
            _logger.info("%s: unknown resource %r", entry, uri[:_LOGGED_NAME_CHARS])
            raise _resource_error(
                mcp_types.INVALID_PARAMS, f"Unknown resource: {uri}", uri
            )
        return await served[owner].read(own_context(ctx, owner), params, registered)

    has_resources = bool(uri_owner or templates)
    server = Server(
        name,
        title=title,
        icons=None if icons is None else list(icons),
        instructions=instructions,
        lifespan=lifespan,
        on_list_tools=list_tools,
        on_call_tool=call_tool,
        on_list_resources=list_resources if has_resources else None,
        on_list_resource_templates=list_templates if templates else None,
        on_read_resource=read_resource if has_resources else None,
    )
    # MCPServer seals the state that a typed tool sends with a question to the
    # client (InputRequiredResult) and checks the echo; a low-level server gets
    # the same middleware here.
    server.middleware.append(
        RequestStateBoundary(RequestStateSecurity.ephemeral(), default_audience=name)
    )
    return server


def build_entry(
    name: str,
    parts: Sequence[Part],
    *,
    title: str | None = None,
    icons: Sequence[mcp_types.Icon] | None = None,
    instructions: str | None = None,
) -> tuple[Any, AbstractAsyncContextManager[None]]:
    """Build the ``(asgi_app, lifespan)`` pair of one entry (``build_server``).

    It is what ``McpMount.app_factory`` returns: the entry is served as the
    default mount is (stateless, JSON responses, no Host checks). The pair serves
    one application start, so the factory builds a new one each time it is called.
    """
    return serve_over_http(
        build_server(name, parts, title=title, icons=icons, instructions=instructions)
    )


__all__ = ["Part", "build_entry", "build_server"]

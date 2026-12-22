"""Toolsets: MCP tools and resources that a mount chooses to serve.

A ``Toolset`` collects tools and resources with decorators. Registering in it
serves nothing: a mount serves the toolsets that its ``Part`` list names
(``fast_domain.ai.entry``), each connected as that mount says, so several mounts
can serve one toolset with different connections. ``@mcp_tool``
(``registry.py``) registers for the default mount instead.

This module only collects definitions. Like ``registry.py`` it does not import
``mcp`` or the HTTP wiring, so a module that defines tools stays light.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, TypeVar, Union

from fast_domain.ai.registry import ToolAnnotations, ToolDefinition

if TYPE_CHECKING:
    from pydantic import ValidationError

_FunctionT = TypeVar("_FunctionT", bound=Callable[..., Any])


@dataclass(frozen=True)
class TypedTool:
    """A tool whose input schema the MCP SDK makes from the function's signature.

    ``annotations`` is a ``ToolAnnotations`` of ``fast_domain.ai.registry`` or
    of ``mcp.types``.
    """

    name: str
    function: Callable[..., Any]
    title: str | None = None
    description: str | None = None
    annotations: Any = None
    meta: dict[str, Any] | None = None


@dataclass(frozen=True)
class ToolsetResource:
    """A resource of a toolset, or a resource template (``{name}`` in the URI)."""

    uri: str
    function: Callable[..., Any]
    name: str | None = None
    title: str | None = None
    description: str | None = None
    mime_type: str | None = None
    meta: dict[str, Any] | None = None


# A tool of a toolset: with a handwritten input schema, or typed.
ToolsetTool = Union[ToolDefinition, TypedTool]


class Toolset:
    """MCP tools and resources that are served together, with their rules.

    ``name`` appears in error messages and logs. The rules:

    - ``connection``: the type of the value that the tools need while a mount
      serves them (an API client, for example). The mount provides it with
      ``Part(connect=...)`` and a typed tool reads it from
      ``ctx.request_context.lifespan_context``. None: they need none.
    - ``shown_errors``: the exception types whose text a caller may see, for
      the tools with a handwritten ``input_schema``. Subclasses count too, so
      name a type that exists for this purpose: with ``ValueError``, the text of
      a pydantic ``ValidationError``, which quotes the input values, is shown as
      well. Any other exception is answered with ``Error executing tool <name>``
      and goes to the log. A typed tool raises the SDK's ``ToolError`` for a text
      that the caller may see.
    - ``argument_errors``: writes the text that a caller of a typed tool sees
      when the arguments do not fit the signature, from the tool name and the
      pydantic ``ValidationError``. An argument that the signature does not have
      is an error of the type ``extra_forbidden``. None: the SDK's text.
    - ``require_marks``: refuse a tool without a ``title`` or ``annotations``.

    Register while the module that defines the tools is imported: a server takes
    what is registered when it is built.
    """

    def __init__(
        self,
        name: str,
        *,
        connection: type | None = None,
        shown_errors: Sequence[type[Exception]] = (),
        argument_errors: Callable[[str, ValidationError], str] | None = None,
        require_marks: bool = False,
    ) -> None:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("a toolset needs a non-empty name")
        self.name = name
        self.connection = _checked_connection(name, connection)
        if not isinstance(shown_errors, Iterable):
            raise TypeError(
                f"toolset {name!r}: shown_errors must be a list of exception types, "
                f"got {shown_errors!r}"
            )
        self.shown_errors = tuple(shown_errors)
        for shown in self.shown_errors:
            if not (isinstance(shown, type) and issubclass(shown, Exception)):
                raise TypeError(
                    f"toolset {name!r}: shown_errors must be exception types, "
                    f"got {shown!r}"
                )
        if argument_errors is not None and not callable(argument_errors):
            raise TypeError(
                f"toolset {name!r}: argument_errors must be a function or None, got "
                f"{type(argument_errors).__name__}"
            )
        self.argument_errors = argument_errors
        self.require_marks = require_marks
        self._tools: dict[str, ToolsetTool] = {}
        self._resources: dict[str, ToolsetResource] = {}

    def __repr__(self) -> str:
        return f"Toolset({self.name!r})"

    @property
    def tools(self) -> Mapping[str, ToolsetTool]:
        """The registered tools by name, in registration order (read-only)."""
        return MappingProxyType(self._tools)

    @property
    def resources(self) -> Mapping[str, ToolsetResource]:
        """The registered resources and templates by URI (read-only)."""
        return MappingProxyType(self._resources)

    def tool(
        self,
        name: str | None = None,
        *,
        title: str | None = None,
        description: str | None = None,
        input_schema: dict[str, Any] | None = None,
        annotations: Any = None,
        meta: dict[str, Any] | None = None,
    ) -> Callable[[_FunctionT], _FunctionT]:
        """Decorator that registers a tool and returns the function unchanged.

        With ``input_schema`` the tool keeps the contract of ``@mcp_tool``: the
        function receives the validated argument dict and returns a dict or a
        ``ToolResult``, and ``description`` is required. The schema describes an
        object (``{"type": "object", ...}``). Without it the MCP SDK reads the
        signature, as ``MCPServer.tool`` does: it makes the schema, validates the
        arguments, passes the ``Context`` and takes a missing ``description``
        from the docstring. Unlike there, a call with an argument that the
        function does not have is refused; the SDK drops the argument. The listed
        schema does not say so. ``MCPServer.tool`` also takes ``icons`` and
        ``structured_output``; this decorator does not.

        ``name`` is the function's name by default. ``annotations`` is a
        ``fast_domain.ai.registry.ToolAnnotations``; a typed tool also takes the
        one of ``mcp.types``. ``ValueError`` refuses a second tool of one name.
        """
        if callable(name):
            raise TypeError(
                f"toolset {self.name!r}: use @toolset.tool(), with the parentheses"
            )

        def register(function: _FunctionT) -> _FunctionT:
            tool_name = self._tool_name(name, function)
            self._check_meta(f"tool {tool_name!r}", meta)
            tool: ToolsetTool
            if input_schema is None:
                _check_typed_marks(self.name, tool_name, title, annotations)
                tool = TypedTool(
                    name=tool_name,
                    function=function,
                    title=title,
                    description=description,
                    annotations=annotations,
                    meta=meta,
                )
            else:
                if not isinstance(description, str) or not description.strip():
                    raise ValueError(
                        f"toolset {self.name!r}: tool {tool_name!r} has an "
                        "input_schema and needs a description"
                    )
                self._check_input_schema(tool_name, input_schema)
                tool = ToolDefinition(
                    name=tool_name,
                    description=description,
                    input_schema=input_schema,
                    handler=function,
                    meta=meta,
                    title=title,
                    annotations=annotations,
                )
            if self.require_marks and (title is None or annotations is None):
                raise ValueError(
                    f"toolset {self.name!r}: tool {tool_name!r} needs a title and "
                    "annotations (require_marks)"
                )
            self._tools[tool_name] = tool
            return function

        return register

    def resource(
        self,
        uri: str,
        *,
        name: str | None = None,
        title: str | None = None,
        description: str | None = None,
        mime_type: str | None = None,
        meta: dict[str, Any] | None = None,
    ) -> Callable[[_FunctionT], _FunctionT]:
        """Decorator that registers a resource and returns the function unchanged.

        The MCP SDK serves it, as ``MCPServer.resource`` does: a URI with
        variables (``ui://app/view-{version}.html``) is a template whose function
        receives them and may take the ``Context``, any other one is a resource
        whose function takes no argument. A missing ``name`` is the function's,
        and a missing ``description`` is its docstring.
        ``MCPServer.resource`` also takes ``icons``, ``annotations`` and
        ``security``; this decorator does not. ``ValueError`` refuses a second
        resource at one URI.
        """
        if callable(uri):
            raise TypeError(
                f"toolset {self.name!r}: use @toolset.resource(uri), with the URI"
            )

        def register(function: _FunctionT) -> _FunctionT:
            if uri in self._resources:
                raise ValueError(
                    f"toolset {self.name!r}: two resources have the URI {uri!r}"
                )
            self._check_meta(f"resource {uri!r}", meta)
            self._resources[uri] = ToolsetResource(
                uri=uri,
                function=function,
                name=name,
                title=title,
                description=description,
                mime_type=mime_type,
                meta=meta,
            )
            return function

        return register

    def _check_meta(self, what: str, meta: Any) -> None:
        if meta is not None and not isinstance(meta, dict):
            raise TypeError(
                f"toolset {self.name!r}: {what}: meta must be a dict or None, got "
                f"{type(meta).__name__}"
            )

    def _check_input_schema(self, tool: str, input_schema: Any) -> None:
        """MCP lists only an object schema; another one fails the whole listing."""
        label = f"toolset {self.name!r}: tool {tool!r}: input_schema must be"
        if not isinstance(input_schema, dict):
            raise TypeError(f"{label} a dict, got {type(input_schema).__name__}")
        if input_schema.get("type") != "object":
            raise ValueError(f'{label} a JSON Schema with "type": "object"')

    def _tool_name(self, name: str | None, function: Callable[..., Any]) -> str:
        tool_name = name or getattr(function, "__name__", None)
        if not tool_name or tool_name == "<lambda>":
            raise ValueError(
                f"toolset {self.name!r}: {function!r} needs a name as a tool"
            )
        if tool_name in self._tools:
            raise ValueError(
                f"toolset {self.name!r}: two tools are named {tool_name!r}"
            )
        return tool_name


def _checked_connection(toolset: str, connection: type | None) -> type | None:
    """Refuse a type that ``isinstance()`` cannot check when a mount starts."""
    if connection is None:
        return None
    try:
        isinstance(None, connection)
        usable = isinstance(connection, type)
    except TypeError:
        usable = False
    if not usable:
        raise TypeError(
            f"toolset {toolset!r}: connection must be a class that isinstance() "
            f"accepts, got {connection!r}"
        )
    return connection


def _check_typed_marks(toolset: str, tool: str, title: Any, annotations: Any) -> None:
    """Check what ``ToolDefinition`` checks for a tool with an ``input_schema``."""
    if title is not None and not (isinstance(title, str) and title.strip()):
        raise ValueError(
            f"toolset {toolset!r}: tool {tool!r}: title must be a non-empty string "
            "or None"
        )
    if annotations is None or isinstance(annotations, ToolAnnotations):
        return
    # Only here, so that this module does not load the SDK: a caller that has
    # the SDK's type has already imported it.
    from mcp.types import ToolAnnotations as SdkToolAnnotations

    if not isinstance(annotations, SdkToolAnnotations):
        raise TypeError(
            f"toolset {toolset!r}: tool {tool!r}: annotations must be a "
            "ToolAnnotations of fast_domain.ai.registry or mcp.types, or None, "
            f"got {type(annotations).__name__}"
        )


__all__ = ["Toolset", "ToolsetResource", "ToolsetTool", "TypedTool"]

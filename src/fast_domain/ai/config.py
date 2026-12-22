"""Configuration for the ai (in-process MCP server) feature."""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from basekit.discovery import normalize_paths

from fast_domain.ai.factories import split_factory

# RSA family only: ``none`` and HS* can never be configured.
EXTERNAL_AUTH_ALGORITHMS = ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512")


def _is_header_safe(value: str) -> bool:
    """Printable ASCII without whitespace, double quotes or backslashes.

    Scopes and URLs are written into ``WWW-Authenticate`` quoted strings.
    """
    return all(0x21 <= ord(char) <= 0x7E and char not in '"\\' for char in value)


def is_loopback_host(host: str | None) -> bool:
    if host is None:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _url_problems(
    name: str,
    value: object,
    *,
    allow_query: bool,
    allow_http_loopback: bool | None,
) -> list[str]:
    """Check one URL field.

    ``allow_http_loopback`` is ``None`` for a field that never accepts ``http``.
    For a field that accepts ``http`` on a loopback host outside production it
    says whether that exception applies now.
    """
    if allow_query:
        expected = "an absolute https URL without a fragment"
    else:
        expected = "an absolute https URL without a query or fragment"
    if not isinstance(value, str) or not value:
        return [f"{name} must be {expected}"]
    if not _is_header_safe(value):
        return [
            f"{name} must not contain whitespace, quotes, backslashes or non-ASCII"
        ]
    try:
        parts = urlsplit(value)
        host = parts.hostname
        _ = parts.port  # raises ValueError for an invalid port
    except ValueError:
        return [f"{name} must be {expected}"]
    if host is None or "#" in value or (not allow_query and "?" in value):
        return [f"{name} must be {expected}"]
    if parts.scheme == "https":
        return []
    if (
        parts.scheme == "http"
        and allow_http_loopback is not None
        and is_loopback_host(host)
    ):
        if allow_http_loopback:
            return []
        return [f"{name} may use http for a loopback host only outside production"]
    return [f"{name} must be {expected}"]


def _string_list_problems(
    name: str, value: object, *, allow_empty: bool, token_entries: bool
) -> list[str]:
    """Check a list of strings.

    ``token_entries`` requires header-safe tokens (scopes); otherwise entries
    only must not have surrounding whitespace.
    """
    if not isinstance(value, (list, tuple)):
        return [f"{name} must be a list of strings"]
    if not value and not allow_empty:
        return [f"{name} must not be empty"]
    for entry in value:
        if not isinstance(entry, str) or not entry:
            return [f"{name} entries must be non-empty strings"]
        if token_entries:
            if not _is_header_safe(entry):
                return [
                    f"{name} entries must not contain whitespace, quotes or "
                    "backslashes"
                ]
        elif entry != entry.strip():
            return [f"{name} entries must not have surrounding whitespace"]
    return []


@dataclass
class McpExternalAuthConfig:
    """OAuth protected-resource settings for one MCP mount (external IdP).

    fast-domain is not an authorization server. An external IdP issues the
    access tokens; the mount publishes RFC 9728 metadata and verifies the JWT
    signature, issuer, audience and subject allowlist. Which IdP is used and
    who is allowed is deployment policy set in the downstream config hook.

    Everything that authenticates one MCP mount is carried by one instance:
    the guard, the verifier and the metadata endpoint receive it as an
    argument from ``setup_ai_feature`` and never read ``config.ai`` themselves.
    """

    issuer: str = field(default="")
    jwks_url: str = field(default="")
    resource: str = field(default="")
    allowed_subjects: list[str] = field(default_factory=list)
    required_scopes: list[str] = field(default_factory=list)
    scopes_supported: list[str] | None = field(default=None)
    algorithms: list[str] = field(default_factory=lambda: ["RS256"])
    jwks_cache_seconds: int = field(default=3600)

    @property
    def resource_path(self) -> str:
        """Path component of ``resource``."""
        return urlsplit(self.resource).path

    @property
    def resource_origin(self) -> str:
        """``scheme://netloc`` of ``resource``, lower-cased."""
        parts = urlsplit(self.resource)
        return f"{parts.scheme}://{parts.netloc}".lower()

    def effective_scopes_supported(self) -> list[str]:
        """Scopes published in the metadata (``required_scopes`` by default)."""
        if self.scopes_supported is None:
            return list(self.required_scopes)
        return list(self.scopes_supported)

    def validate(
        self, *, auth_issuer: str | None, allow_http_loopback: bool
    ) -> list[str]:
        """Return every configuration problem (an empty list when valid).

        ``auth_issuer`` is ``config.auth.access_token_issuer``: the external
        issuer must differ from it because the guard routes a bearer token by
        its unverified ``iss`` claim. ``allow_http_loopback`` permits an
        ``http`` ``resource`` on a loopback host (non-production only).
        """
        problems: list[str] = []
        problems += _url_problems(
            "issuer", self.issuer, allow_query=True, allow_http_loopback=None
        )
        problems += _url_problems(
            "jwks_url", self.jwks_url, allow_query=True, allow_http_loopback=None
        )
        resource_problems = _url_problems(
            "resource",
            self.resource,
            allow_query=False,
            allow_http_loopback=allow_http_loopback,
        )
        problems += resource_problems
        if not resource_problems and self.resource_path in ("", "/"):
            problems.append(
                "resource must include a path (for example https://host/mcp)"
            )
        if auth_issuer is not None and self.issuer == auth_issuer:
            problems.append("issuer must differ from config.auth.access_token_issuer")

        problems += _string_list_problems(
            "allowed_subjects",
            self.allowed_subjects,
            allow_empty=False,
            token_entries=False,
        )
        problems += _string_list_problems(
            "required_scopes",
            self.required_scopes,
            allow_empty=True,
            token_entries=True,
        )
        if self.scopes_supported is not None:
            problems += _string_list_problems(
                "scopes_supported",
                self.scopes_supported,
                allow_empty=True,
                token_entries=True,
            )

        algorithm_problems = _string_list_problems(
            "algorithms", self.algorithms, allow_empty=False, token_entries=False
        )
        problems += algorithm_problems
        if not algorithm_problems:
            unsupported = [
                name for name in self.algorithms if name not in EXTERNAL_AUTH_ALGORITHMS
            ]
            if unsupported:
                problems.append(
                    f"algorithms must be a subset of {list(EXTERNAL_AUTH_ALGORITHMS)}; "
                    f"unsupported: {unsupported}"
                )

        if (
            not isinstance(self.jwks_cache_seconds, int)
            or isinstance(self.jwks_cache_seconds, bool)
            or self.jwks_cache_seconds <= 0
        ):
            problems.append("jwks_cache_seconds must be a positive integer")
        return problems


def external_auth_problems(cfg: Any, external_auth: McpExternalAuthConfig) -> list[str]:
    """Problems of ``external_auth`` for the application config ``cfg``.

    ``cfg`` is ``fast_domain.config.config`` (or a stand-in): only its ``auth``
    and ``exec_env`` are read, so this module does not import it.
    """
    return external_auth.validate(
        auth_issuer=cfg.auth.access_token_issuer,
        allow_http_loopback=not cfg.auth.is_production_env(cfg.exec_env),
    )


@dataclass
class McpMount:
    """An extra MCP mount that a downstream application builds itself.

    The mount is served at ``path`` behind the same auth guard as the default
    mount, with its own ``external_auth`` bundle. ``app_factory`` is
    ``"package.module:function"``; it is called once per application startup
    with this ``McpMount`` and returns ``(asgi_app, lifespan)``: the ASGI
    callable that serves MCP requests and an async context manager that runs for
    the lifetime of the app. The callable must not route by path.
    See "Extra MCP mounts" in ``docs/guides/ai/README.md``.
    """

    name: str
    path: str
    app_factory: str
    external_auth: McpExternalAuthConfig | None = field(default=None)
    # Whether fast-domain admin tokens are accepted next to external ones.
    accept_admin_tokens: bool = field(default=True)
    # Free values for the factory (for example the shop URL).
    params: dict[str, str] = field(default_factory=dict)


# How the JSON text of a dict tool result is written (AiConfig.tool_result_text).
TOOL_RESULT_TEXT_INDENTED = "indented"
TOOL_RESULT_TEXT_COMPACT = "compact"
TOOL_RESULT_TEXTS = (TOOL_RESULT_TEXT_INDENTED, TOOL_RESULT_TEXT_COMPACT)


@dataclass
class AiConfig:
    """Feature settings for fast_domain.ai.

    The ai feature mounts an in-process MCP server on the FastAPI application as
    an ASGI sub-app. It is disabled by default. Downstream repositories add
    their own MCP tools by listing tool packages in ``tool_packages``; the
    feature imports each package at setup time so their ``@mcp_tool`` decorators
    register as a side effect. ``mounts`` adds MCP mounts that the downstream
    application builds itself (``McpMount``).
    """

    enable: bool = field(default=False)
    router_path: str = field(default="fast_domain.ai.api")
    mount_path: str = field(default="/mcp")
    tool_packages: list[str] = field(default_factory=list)
    expose_builtin_task_log_tools: bool = field(default=True)
    expose_builtin_error_log_tools: bool = field(default=True)
    external_auth: McpExternalAuthConfig | None = field(default=None)
    allow_in_production: bool = field(default=False)
    mounts: list[McpMount] = field(default_factory=list)
    # The most bytes of images one tool result may carry (ToolResult.images,
    # summed before encoding). A result over it is answered as a tool error.
    tool_image_max_bytes: int = field(default=1024 * 1024)
    # What the default MCP server tells a client about itself (MCP
    # "instructions"): what it is for, which tool answers what. None sends
    # none. Extra mounts build their own servers and set their own.
    instructions: str | None = field(default=None)
    # How the JSON text of a dict tool result is written: "indented"
    # (indent=2, non-ASCII escaped, as the 1.x SDK did) or "compact" (no
    # whitespace, characters kept). The structured content is the same.
    tool_result_text: str = field(default=TOOL_RESULT_TEXT_INDENTED)
    # Builds the server of the default mount and of the stdio entry point:
    # "package.module:function", called without arguments, returning what
    # fast_domain.ai.entry.build_server returns. None serves the tools that
    # @mcp_tool registered.
    server_factory: str | None = field(default=None)

    def get_tool_packages(self) -> list[str]:
        return normalize_paths(self.tool_packages)


def server_settings_problems(ai: Any) -> list[str]:
    """Problems of the settings of the default MCP server (``config.ai``).

    ``instructions`` is None or a non-empty string; ``tool_result_text`` is one
    of ``TOOL_RESULT_TEXTS``; ``tool_image_max_bytes`` is an integer (not a
    bool). Zero or less is valid: no image can be returned. ``server_factory`` is
    None or has the shape ``package.module:function`` (startup imports it).
    """
    problems: list[str] = []
    instructions = ai.instructions
    if instructions is not None and (
        not isinstance(instructions, str) or not instructions.strip()
    ):
        problems.append("instructions must be a non-empty string or None")
    if ai.tool_result_text not in TOOL_RESULT_TEXTS:
        problems.append(
            "tool_result_text must be one of: " + ", ".join(TOOL_RESULT_TEXTS)
        )
    image_max_bytes = ai.tool_image_max_bytes
    if not isinstance(image_max_bytes, int) or isinstance(image_max_bytes, bool):
        problems.append("tool_image_max_bytes must be an integer")
    if ai.server_factory is not None and split_factory(ai.server_factory) is None:
        problems.append("server_factory must be 'package.module:function' or None")
    return problems

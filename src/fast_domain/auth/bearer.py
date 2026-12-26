"""Read the bearer token of an ``Authorization`` header.

This module imports nothing but ``typing`` at runtime, so the MCP guard
(``fast_domain.ai.api.auth_guard``) can use it without loading another auth
module or an optional dependency.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from starlette.requests import HTTPConnection


def read_bearer_token(request: HTTPConnection) -> str | None:
    """Return the token of ``Authorization: Bearer <token>``, or ``None``.

    The scheme matches in any letter case and must be followed by a space.
    Whitespace around the token is removed. A missing header, another scheme
    and a scheme without a token all give ``None``.

    ``config.auth.enable_bearer`` is not read here: the caller decides whether
    a bearer token is accepted.
    """
    header = request.headers.get("authorization")
    if header and header.lower().startswith("bearer "):
        return header[len("bearer ") :].strip() or None
    return None

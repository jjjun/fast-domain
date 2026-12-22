"""Factories that the configuration names as ``"package.module:function"``.

``config.ai.server_factory`` (the server of the default mount) and
``McpMount.app_factory`` (the app of an extra mount) are loaded, called and
refused in the same way. This module imports neither ``mcp`` nor the HTTP wiring:
``config.py`` checks the shape of a setting with ``split_factory``.
"""

from __future__ import annotations

import inspect
from importlib import import_module
from typing import Any


def split_factory(spec: Any) -> tuple[str, str] | None:
    """Split ``"package.module:function"``; ``None`` for any other value."""
    if not isinstance(spec, str):
        return None
    module_path, separator, function_name = spec.partition(":")
    if not separator or not module_path or not function_name:
        return None
    return module_path, function_name


def call_factory(spec: Any, *args: Any, setting: str, owner: str = "") -> Any:
    """Import the function that ``spec`` names, call it and return its result.

    Raises ``RuntimeError`` when it cannot be imported, is not a plain function,
    or raises. ``setting`` is the setting that holds ``spec``, and ``owner``
    starts every message (for example ``"MCP mount 'a': "``).
    """
    names = split_factory(spec)
    if names is None:
        raise RuntimeError(
            f"{owner}{setting} {spec!r} must be 'package.module:function'"
        )
    module_path, function_name = names
    try:
        module = import_module(module_path)
    except Exception as exc:
        raise RuntimeError(
            f"{owner}cannot import the module of {setting} {spec!r}: {exc}"
        ) from exc
    factory = getattr(module, function_name, None)
    if not callable(factory):
        raise RuntimeError(f"{owner}{setting} {spec!r} is not a callable")
    try:
        result = factory(*args)
    except Exception as exc:
        raise RuntimeError(
            f"{owner}{setting} {spec!r} raised {type(exc).__name__}: {exc}"
        ) from exc
    if inspect.isawaitable(result):
        if inspect.iscoroutine(result):
            result.close()
        raise RuntimeError(
            f"{owner}{setting} {spec!r} must be a plain function, not a "
            "coroutine function"
        )
    return result


__all__ = ["call_factory", "split_factory"]

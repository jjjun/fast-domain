"""Environment overrides for the ai (MCP) feature.

``apply_ai_external_auth_env_overrides`` is the shared piece: downstream hooks
call it too, so one parser and one set of variable names exist. This module is
imported by ``fast_domain.config_hook`` while ``repom.config`` is still loading,
so it must not import ``fast_domain.config``, PyJWT or ``mcp`` at module level.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from fast_domain.runtime_env import parse_bool_env, parse_int_env

AI_ENABLED_ENV = "FAST_DOMAIN_AI_ENABLED"


def _verbatim(name: str, value: str) -> str:
    return value


def _comma_separated(name: str, value: str) -> list[str]:
    return [entry.strip() for entry in value.split(",") if entry.strip()]


def _whitespace_separated(name: str, value: str) -> list[str]:
    # A scope token may contain a comma, so scopes are never split on commas.
    return value.split()


# (environment variable, McpExternalAuthConfig field, parser)
_EXTERNAL_AUTH_VARIABLES: tuple[tuple[str, str, Callable[[str, str], Any]], ...] = (
    ("FAST_DOMAIN_AI_EXTERNAL_AUTH_ISSUER", "issuer", _verbatim),
    ("FAST_DOMAIN_AI_EXTERNAL_AUTH_JWKS_URL", "jwks_url", _verbatim),
    ("FAST_DOMAIN_AI_EXTERNAL_AUTH_RESOURCE", "resource", _verbatim),
    (
        "FAST_DOMAIN_AI_EXTERNAL_AUTH_ALLOWED_SUBJECTS",
        "allowed_subjects",
        _comma_separated,
    ),
    (
        "FAST_DOMAIN_AI_EXTERNAL_AUTH_REQUIRED_SCOPES",
        "required_scopes",
        _whitespace_separated,
    ),
    (
        "FAST_DOMAIN_AI_EXTERNAL_AUTH_SCOPES_SUPPORTED",
        "scopes_supported",
        _whitespace_separated,
    ),
    ("FAST_DOMAIN_AI_EXTERNAL_AUTH_ALGORITHMS", "algorithms", _comma_separated),
    (
        "FAST_DOMAIN_AI_EXTERNAL_AUTH_JWKS_CACHE_SECONDS",
        "jwks_cache_seconds",
        parse_int_env,
    ),
)

# Only these variables create a bundle; the optional ones alone never do.
_BUNDLE_FIELDS = frozenset({"issuer", "jwks_url", "resource", "allowed_subjects"})


def _read_env(name: str) -> str | None:
    """Return the variable, treating unset and blank values as not set."""
    value = os.getenv(name)
    if value is None or not value.strip():
        return None
    return value


def apply_ai_external_auth_env_overrides(config: dataclass) -> None:
    """Apply ``config.ai.external_auth`` overrides from environment variables.

    Each variable that is set replaces one field of the bundle. When
    ``config.ai.external_auth`` is ``None`` and at least one of ISSUER,
    JWKS_URL, RESOURCE or ALLOWED_SUBJECTS is set, a bundle is started from
    ``McpExternalAuthConfig()``; the optional variables alone never create one.
    A bundle set by the hook earlier is replaced by a modified copy, not mutated.

    Nothing is validated here. ``validate_external_auth`` reports an incomplete
    bundle at startup, so a partial set of variables fails startup instead of
    running without external auth. ``allow_in_production`` has no variable on
    purpose: exposing the mount in production stays a decision in the
    downstream hook. A subject that contains a comma cannot be given through
    ALLOWED_SUBJECTS; set it in the hook.
    """
    if not hasattr(config, "ai"):
        return

    overrides: dict[str, Any] = {}
    for env_name, field_name, parse in _EXTERNAL_AUTH_VARIABLES:
        value = _read_env(env_name)
        if value is not None:
            overrides[field_name] = parse(env_name, value)
    if not overrides:
        return

    external_auth = config.ai.external_auth
    if external_auth is None:
        if _BUNDLE_FIELDS.isdisjoint(overrides):
            return
        # Imported here: the module is loaded before fast_domain.config exists.
        from fast_domain.ai.config import McpExternalAuthConfig

        external_auth = McpExternalAuthConfig()
    config.ai.external_auth = replace(external_auth, **overrides)


def apply_ai_env_overrides(config: dataclass) -> None:
    """Apply ``FAST_DOMAIN_AI_ENABLED`` and the external auth variables."""
    if not hasattr(config, "ai"):
        return

    raw_enabled = _read_env(AI_ENABLED_ENV)
    if raw_enabled is not None:
        config.ai.enable = parse_bool_env(AI_ENABLED_ENV, raw_enabled)
    apply_ai_external_auth_env_overrides(config)

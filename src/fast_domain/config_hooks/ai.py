"""Environment overrides for the ai (MCP) feature.

``apply_ai_external_auth_env_overrides`` is the shared piece: downstream hooks
call it too, so one parser and one set of variable names exist. This module is
imported by ``fast_domain.config_hook`` while ``repom.config`` is still loading,
so it must not import ``fast_domain.config``, PyJWT or ``mcp`` at module level.

``apply_ai_mount_env_overrides`` is the same for the extra mounts in
``config.ai.mounts``. Only a hook that declares those mounts calls it, after it
has set the list; ``apply_ai_env_overrides`` never reads those variables.
"""

from __future__ import annotations

import os
import re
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

_AI_ENV_PREFIX = "FAST_DOMAIN_AI_"
_MOUNT_ENV_PREFIX = f"{_AI_ENV_PREFIX}MOUNT_"


def _read_env(name: str) -> str | None:
    """Return the variable, treating unset and blank values as not set."""
    value = os.getenv(name)
    if value is None or not value.strip():
        return None
    return value


def _bundle_with_overrides(external_auth: Any, overrides: dict[str, Any]) -> Any:
    """Return a modified copy of the bundle, or ``None`` when none is to be set.

    A missing bundle is started from ``McpExternalAuthConfig()`` only when one
    of the required fields is among the overrides.
    """
    if external_auth is None:
        if _BUNDLE_FIELDS.isdisjoint(overrides):
            return None
        # Imported here: the module is loaded before fast_domain.config exists.
        from fast_domain.ai.config import McpExternalAuthConfig

        external_auth = McpExternalAuthConfig()
    return replace(external_auth, **overrides)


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

    external_auth = _bundle_with_overrides(config.ai.external_auth, overrides)
    if external_auth is not None:
        config.ai.external_auth = external_auth


def _mount_env_token(name: object) -> str:
    """Return the upper-case token of a mount name used in its variable names."""
    if not isinstance(name, str):
        return ""
    return re.sub(r"[^A-Z0-9]", "_", name.upper())


def _mount_variable(env_name: str, token: str) -> str:
    """Map a default-mount variable to the variable of the mount with ``token``.

    ``FAST_DOMAIN_AI_EXTERNAL_AUTH_ISSUER`` becomes
    ``FAST_DOMAIN_AI_MOUNT_<TOKEN>_EXTERNAL_AUTH_ISSUER``.
    """
    return f"{_MOUNT_ENV_PREFIX}{token}_{env_name.removeprefix(_AI_ENV_PREFIX)}"


def apply_ai_mount_env_overrides(config: dataclass) -> None:
    """Apply per-mount ``external_auth`` overrides from environment variables.

    Only a downstream hook that declares ``config.ai.mounts`` calls this, after
    it has set the list. ``apply_ai_env_overrides`` and
    ``fast_domain.config_hook`` never read these variables, so a deployment
    whose hook does not call the helper ignores them silently.

    For the mount named ``shop-a`` the variables are
    ``FAST_DOMAIN_AI_MOUNT_SHOP_A_EXTERNAL_AUTH_<FIELD>``, with the same eight
    ``<FIELD>`` suffixes, parsers and bundle rule as the default mount
    (``apply_ai_external_auth_env_overrides``). The token is the mount name in
    upper case with every character outside ``A-Z`` and ``0-9`` replaced by
    ``_``. The environment never creates a mount, and ``allow_in_production``,
    ``accept_admin_tokens``, ``path``, ``app_factory`` and ``params`` have no
    variable: they stay decisions in code. A mount and a bundle set by the hook
    are replaced by modified copies, not mutated.

    With no non-blank ``FAST_DOMAIN_AI_MOUNT_`` variable set this does nothing,
    whatever the mount names are. Otherwise it raises ``ValueError`` when a
    mount name maps to an empty token, when two mounts map to the same token, or
    when a variable does not match any declared mount and field (a typo would
    otherwise leave the mount with the values from code). Nothing else is
    validated here; ``validate_mounts`` reports an incomplete bundle at startup.
    """
    if not hasattr(config, "ai"):
        return

    set_names = [
        name
        for name in os.environ
        if name.startswith(_MOUNT_ENV_PREFIX) and _read_env(name) is not None
    ]
    if not set_names:
        return

    mounts_by_token: dict[str, list[Any]] = {}
    for mount in config.ai.mounts:
        mounts_by_token.setdefault(_mount_env_token(mount.name), []).append(mount)
    if "" in mounts_by_token:
        names = [mount.name for mount in mounts_by_token[""]]
        raise ValueError(
            f"MCP mount name(s) {names} map to an empty environment token; "
            f"{_MOUNT_ENV_PREFIX}* variables are set, so every mount needs a name "
            "with at least one character"
        )
    for token, group in mounts_by_token.items():
        if len(group) > 1:
            names = [mount.name for mount in group]
            raise ValueError(
                f"MCP mounts {names} map to the same environment token {token!r} "
                f"for {_MOUNT_ENV_PREFIX}* variables; rename one of them"
            )

    # variable -> (position in config.ai.mounts, bundle field, parser)
    variables: dict[str, tuple[int, str, Callable[[str, str], Any]]] = {}
    for position, mount in enumerate(config.ai.mounts):
        token = _mount_env_token(mount.name)
        for env_name, field_name, parse in _EXTERNAL_AUTH_VARIABLES:
            variables[_mount_variable(env_name, token)] = (position, field_name, parse)
    unmatched = sorted(name for name in set_names if name not in variables)
    if unmatched:
        raise ValueError(
            f"{', '.join(unmatched)} does not match any declared MCP mount; "
            f"known tokens: {sorted(mounts_by_token) or 'none'}. The environment "
            f"only overrides {_MOUNT_ENV_PREFIX}<TOKEN>_EXTERNAL_AUTH_<FIELD> of "
            "mounts declared in config.ai.mounts and never creates a mount"
        )

    overrides: dict[int, dict[str, Any]] = {}
    for env_name, (position, field_name, parse) in variables.items():
        value = _read_env(env_name)
        if value is not None:
            overrides.setdefault(position, {})[field_name] = parse(env_name, value)

    mounts = list(config.ai.mounts)
    for position, values in overrides.items():
        external_auth = _bundle_with_overrides(mounts[position].external_auth, values)
        if external_auth is not None:
            mounts[position] = replace(mounts[position], external_auth=external_auth)
    config.ai.mounts = mounts


def apply_ai_env_overrides(config: dataclass) -> None:
    """Apply ``FAST_DOMAIN_AI_ENABLED`` and the external auth variables."""
    if not hasattr(config, "ai"):
        return

    raw_enabled = _read_env(AI_ENABLED_ENV)
    if raw_enabled is not None:
        config.ai.enable = parse_bool_env(AI_ENABLED_ENV, raw_enabled)
    apply_ai_external_auth_env_overrides(config)

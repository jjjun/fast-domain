"""Validation of ``config.ai.mounts``.

Pure checks over the configuration: nothing here touches an application, the
guard or the MCP server. ``validate_mounts`` fails startup (``setup_ai_feature``)
and ``mount_problems`` is what ``ai.doctor`` reports, so a configuration the
server would refuse is reported before the restart. ``split_factory`` is shared
with ``mounts.py``, which splits ``app_factory`` again before the import.
"""

from __future__ import annotations

from typing import Any

from fast_domain.ai.api.protected_resource import metadata_path
from fast_domain.ai.config import (
    McpExternalAuthConfig,
    McpMount,
    external_auth_problems,
)
from fast_domain.ai.principal import DEFAULT_MOUNT_NAME

DEFAULT_MOUNT_LABEL = "the default mount (config.ai.mount_path)"


def _mount_label(mount: McpMount, index: int, *, name_is_unique: bool) -> str:
    """How a message names a mount; the index tells apart mounts with one name."""
    if not isinstance(mount.name, str) or not mount.name:
        return f"config.ai.mounts[{index}]"
    if name_is_unique:
        return f"mount {mount.name!r}"
    return f"mount {mount.name!r} (config.ai.mounts[{index}])"


def is_valid_mount_path(path: Any) -> bool:
    return (
        isinstance(path, str)
        and path.startswith("/")
        and bool(path.rstrip("/"))
        and not any(char.isspace() or char in "?#{}" for char in path)
    )


def _resource_path(external_auth: McpExternalAuthConfig) -> str | None:
    """Path component of ``resource``, or ``None`` when it cannot be read."""
    resource = external_auth.resource
    if not isinstance(resource, str) or not resource:
        return None
    try:
        return external_auth.resource_path
    except ValueError:
        return None


def _is_valid_params(params: Any) -> bool:
    return isinstance(params, dict) and all(
        isinstance(key, str) and isinstance(value, str) for key, value in params.items()
    )


def split_factory(app_factory: Any) -> tuple[str, str] | None:
    """Split ``"package.module:function"``; ``None`` for any other value."""
    if not isinstance(app_factory, str):
        return None
    module_path, separator, function_name = app_factory.partition(":")
    if not separator or not module_path or not function_name:
        return None
    return module_path, function_name


def _mount_own_problems(mount: McpMount, label: str, *, cfg: Any) -> list[str]:
    """Problems of one mount that do not involve another mount."""
    problems: list[str] = []
    if not isinstance(mount.name, str) or not mount.name:
        problems.append(f"{label} name must be a non-empty string")
    elif mount.name == DEFAULT_MOUNT_NAME:
        problems.append(
            f"{label} name {DEFAULT_MOUNT_NAME!r} is reserved for the default mount"
        )

    if not is_valid_mount_path(mount.path):
        problems.append(
            f"{label} path {mount.path!r} must start with '/', must not be '/' "
            "and must not contain whitespace, '?', '#', '{' or '}'"
        )

    if split_factory(mount.app_factory) is None:
        problems.append(
            f"{label} app_factory {mount.app_factory!r} must be "
            "'package.module:function'"
        )

    if not _is_valid_params(mount.params):
        problems.append(f"{label} params must be a dict of str to str")
    if not isinstance(mount.accept_admin_tokens, bool):
        problems.append(f"{label} accept_admin_tokens must be a bool")

    external_auth = mount.external_auth
    if external_auth is None:
        if mount.accept_admin_tokens is False:
            problems.append(f"{label} accept_admin_tokens=False requires external_auth")
    elif not isinstance(external_auth, McpExternalAuthConfig):
        problems.append(f"{label} external_auth must be a McpExternalAuthConfig")
    else:
        problems += [
            f"{label} external_auth: {problem}"
            for problem in external_auth_problems(cfg, external_auth)
        ]
        resource_path = _resource_path(external_auth)
        if (
            resource_path is not None
            and resource_path.rstrip("/")
            and is_valid_mount_path(mount.path)
            and resource_path.rstrip("/") != mount.path.rstrip("/")
        ):
            problems.append(
                f"{label} external_auth.resource path {resource_path!r} must "
                f"equal the mount path {mount.path!r}"
            )
    return problems


def _paths_overlap(first: str, second: str) -> bool:
    """Whether the paths are equal or one is a path-segment prefix of the other."""
    return (
        first == second
        or first.startswith(second + "/")
        or second.startswith(first + "/")
    )


def _cross_mount_problems(
    cfg: Any, labelled_mounts: list[tuple[str, McpMount]]
) -> list[str]:
    """Problems that involve two mounts; every message names both."""
    problems: list[str] = []

    for position, (first_label, first) in enumerate(labelled_mounts):
        for second_label, second in labelled_mounts[position + 1 :]:
            if isinstance(first.name, str) and first.name and first.name == second.name:
                problems.append(
                    f"{first_label} and {second_label} have the same name "
                    f"{first.name!r}"
                )

    paths: list[tuple[str, str]] = [
        (DEFAULT_MOUNT_LABEL, cfg.ai.mount_path.rstrip("/"))
    ]
    paths += [
        (label, mount.path.rstrip("/"))
        for label, mount in labelled_mounts
        if is_valid_mount_path(mount.path)
    ]
    for position, (first_label, first_path) in enumerate(paths):
        for second_label, second_path in paths[position + 1 :]:
            if first_path == second_path:
                problems.append(
                    f"{first_label} and {second_label} use the same path {first_path!r}"
                )
            elif _paths_overlap(first_path, second_path):
                problems.append(
                    f"{first_label} path {first_path!r} and {second_label} path "
                    f"{second_path!r} overlap: one is a path-segment prefix of "
                    "the other"
                )

    bundles: list[tuple[str, McpExternalAuthConfig]] = []
    if isinstance(cfg.ai.external_auth, McpExternalAuthConfig):
        bundles.append((DEFAULT_MOUNT_LABEL, cfg.ai.external_auth))
    bundles += [
        (label, mount.external_auth)
        for label, mount in labelled_mounts
        if isinstance(mount.external_auth, McpExternalAuthConfig)
    ]
    bundles = [
        (label, bundle)
        for label, bundle in bundles
        if _resource_path(bundle) is not None
    ]
    for position, (first_label, first) in enumerate(bundles):
        for second_label, second in bundles[position + 1 :]:
            if first.resource == second.resource:
                problems.append(
                    f"{first_label} and {second_label} use the same "
                    f"external_auth.resource {first.resource!r}"
                )
            elif metadata_path(first) == metadata_path(second):
                problems.append(
                    f"{first_label} and {second_label} would publish their "
                    f"protected resource metadata at the same route "
                    f"{metadata_path(first)!r}"
                )
    return problems


def mount_problems(cfg: Any) -> list[str]:
    """Return every problem of ``cfg.ai.mounts`` (an empty list when valid).

    Checks each mount on its own, then the mounts against each other and
    against the default mount: unique names, no overlapping paths, pairwise
    different ``resource`` values and metadata routes.
    """
    mounts = cfg.ai.mounts
    if not mounts:
        return []
    problems: list[str] = []
    labelled_mounts: list[tuple[str, McpMount]] = []
    names = [mount.name for mount in mounts if isinstance(mount, McpMount)]
    for index, mount in enumerate(mounts):
        if not isinstance(mount, McpMount):
            problems.append(f"config.ai.mounts[{index}] must be a McpMount")
            continue
        label = _mount_label(mount, index, name_is_unique=names.count(mount.name) == 1)
        labelled_mounts.append((label, mount))
        problems += _mount_own_problems(mount, label, cfg=cfg)
    problems += _cross_mount_problems(cfg, labelled_mounts)
    return problems


def validate_mounts(cfg: Any) -> None:
    """Fail startup when ``config.ai.mounts`` is misconfigured (every environment)."""
    problems = mount_problems(cfg)
    if problems:
        raise RuntimeError("Invalid config.ai.mounts: " + "; ".join(problems) + ".")

"""The configuration checks of ``ai.doctor``: mounts, ``external_auth``, production."""

from __future__ import annotations

from typing import Any

from fast_domain.ai.api.guard_log import loggable
from fast_domain.ai.api.mount_validation import mount_problems
from fast_domain.ai.config import (
    McpExternalAuthConfig,
    McpMount,
    external_auth_problems,
)
from fast_domain.ai.ops.doctor.common import DoctorRun, join_paths
from fast_domain.ai.principal import DEFAULT_MOUNT_NAME
from fast_domain.auth.ops.doctor import Diagnostic


def find_mount(config: Any, name: str) -> McpMount | None:
    for mount in config.ai.mounts:
        if isinstance(mount, McpMount) and mount.name == name:
            return mount
    return None


def _mount_names(config: Any) -> list[str]:
    return [
        mount.name
        for mount in config.ai.mounts
        if isinstance(mount, McpMount) and isinstance(mount.name, str) and mount.name
    ]


def unknown_mount(config: Any, name: str) -> Diagnostic:
    """The one diagnostic of a run whose ``--mount`` names no configured mount."""
    return Diagnostic(
        level="fail",
        name="mount",
        message=f"unknown mount {loggable(name)}; configured mounts: "
        + ", ".join([DEFAULT_MOUNT_NAME, *_mount_names(config)]),
    )


def check_mounts(run: DoctorRun) -> None:
    """Name the mount this run checks, then report ``mount_problems`` of the config."""
    config = run.config
    extra = run.mount
    mounts = config.ai.mounts
    if extra is not None:
        run.add(
            "hint",
            "mount",
            f"checking the extra mount {extra.name!r} (path {extra.path!r}); no "
            "other mount is checked in this run",
        )
    elif _mount_names(config):
        run.add(
            "hint",
            "mount",
            "checking the default mount; extra mounts not checked: "
            + ", ".join(_mount_names(config))
            + "; run with --mount NAME to check one",
        )
    if not mounts:
        return
    problems = mount_problems(config)
    if not problems:
        run.add("ok", "mount config", "config.ai.mounts is valid")
        return
    for problem in problems:
        run.add("fail", "mount config", problem)


def check_admin_tokens(run: DoctorRun) -> None:
    mount = run.mount
    accepted = mount.accept_admin_tokens
    if accepted is True:
        detail = "fast-domain admin tokens are accepted next to external tokens"
    elif accepted is False:
        detail = (
            "fast-domain admin tokens are refused; only external tokens are accepted"
        )
    else:
        detail = f"{accepted!r} is not a bool"
    run.add(
        "hint",
        "accept_admin_tokens",
        f"mount {mount.name!r} accept_admin_tokens: {detail}",
    )


def check_external_auth(run: DoctorRun) -> bool:
    """Report the bundle. Return whether it is present and valid.

    ``run.mount`` is the extra mount whose bundle this is, ``None`` for the
    default mount. An extra mount may go without a bundle (admin tokens only).
    """
    external_auth = run.external_auth
    mount = run.mount
    where = (
        "config.ai.external_auth"
        if mount is None
        else f"mount {mount.name!r} external_auth"
    )
    if external_auth is None:
        if mount is not None:
            run.add(
                "warn",
                "external_auth present",
                f"{where} is not set; the mount accepts fast-domain admin tokens only",
            )
            return False
        run.add(
            "fail",
            "external_auth present",
            "config.ai.external_auth is not set; set the "
            "FAST_DOMAIN_AI_EXTERNAL_AUTH_* variables or the downstream hook",
        )
        return False
    run.add("ok", "external_auth present", f"{where} is set")
    if not isinstance(external_auth, McpExternalAuthConfig):
        run.add(
            "fail",
            "external_auth config",
            f"{where} must be a McpExternalAuthConfig",
        )
        return False

    problems = external_auth_problems(run.config, external_auth)
    if not problems:
        run.add("ok", "external_auth config", "external_auth config is valid")
        return True
    for problem in problems:
        run.add("fail", "external_auth config", problem)
    return False


def check_production_opt_in(run: DoctorRun) -> None:
    config = run.config
    if not config.auth.is_production_env(config.exec_env):
        run.add("ok", "production opt-in", "exec_env is not production")
    elif config.ai.allow_in_production:
        run.add("ok", "production opt-in", "config.ai.allow_in_production is set")
    else:
        run.add(
            "warn",
            "production opt-in",
            "exec_env is production and config.ai.allow_in_production is false; "
            "the production security check fails the MCP mount",
        )


def check_public_paths(run: DoctorRun) -> None:
    run.add(
        "hint",
        "public paths",
        f"a forwarder in front of this server must pass exactly {join_paths(run.public_list)}; "
        "no other path of the server needs to be public",
    )

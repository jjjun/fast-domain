"""Read-only diagnostics for the MCP mount with an external IdP (``ai.doctor``).

Checks the configured ``config.ai.external_auth`` bundle, the IdP metadata that
ChatGPT depends on, and (with a base URL) the server's own metadata and
challenge routes and whether the public host forwards more than the public
paths. It never reads or prints a token or key material. Values that come from
a remote document are printed with ``repr``, cut to a fixed length. It prints
the paths and status codes of the exposure probes, never a response body or a
header value.

With ``mount`` it runs the same checks against one extra mount of
``config.ai.mounts`` (its ``external_auth`` and its path) instead of the default
mount. ``mount_problems`` of the whole configuration is reported on every run
that checks a mount.

The only requests it makes:

- the IdP discovery document (up to two URLs) and the JWKS at ``jwks_url``,
  through the ``auth`` egress profile;
- with ``base_url``: ``GET`` of the protected resource metadata route and an
  anonymous ``POST`` of the MCP path (plus its slash-redirect target), through a
  plain client that is not profile-routed;
- with ``base_url`` (when the exposure check runs): anonymous ``GET`` probes of
  paths that are not public, through the same plain client, each compared with
  the answer of the server itself at ``local_url`` (default
  ``http://127.0.0.1:<server_port>``), through a plain client with
  ``trust_env=False``. Redirects are never followed.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import Any

import httpx

from fast_domain.ai.ops.doctor.common import DoctorRun
from fast_domain.ai.ops.doctor.configuration import (
    check_admin_tokens,
    check_external_auth,
    check_mounts,
    check_production_opt_in,
    check_public_paths,
    find_mount,
    unknown_mount,
)
from fast_domain.ai.ops.doctor.idp import (
    CHATGPT_STABLE_CLIENT_ID,
    CHATGPT_STABLE_REDIRECT_URI,
    OPENAI_DOCS_READ_ON,
    check_idp,
)
from fast_domain.ai.ops.doctor.server import check_base_url
from fast_domain.ai.principal import DEFAULT_MOUNT_NAME
from fast_domain.auth.ops.doctor import Diagnostic
from fast_domain.egress.config import EGRESS_PROFILE_AUTH
from fast_domain.egress.httpx_client import build_routed_httpx_client

__all__ = [
    "CHATGPT_STABLE_CLIENT_ID",
    "CHATGPT_STABLE_REDIRECT_URI",
    "IDP_TIMEOUT_SECONDS",
    "OPENAI_DOCS_READ_ON",
    "PROBE_TIMEOUT_SECONDS",
    "run_ai_doctor",
]

IDP_TIMEOUT_SECONDS = 10.0
PROBE_TIMEOUT_SECONDS = 5.0

_SKIPPED = "idp and base-url checks skipped"


def run_ai_doctor(
    config: Any,
    *,
    mount: str | None = None,
    base_url: str | None = None,
    idp_client: httpx.Client | None = None,
    probe_client: httpx.Client | None = None,
    local_url: str | None = None,
    local_client: httpx.Client | None = None,
) -> list[Diagnostic]:
    """Diagnose ``config.ai.external_auth`` and the IdP it points at.

    ``mount`` is the name of an extra mount in ``config.ai.mounts``: its
    ``external_auth`` and path are diagnosed instead. ``None`` and ``default``
    mean the default mount. ``local_url`` is the URL of the server itself for
    the exposure check (default ``http://127.0.0.1:<config.server_port>``).
    ``idp_client``, ``probe_client`` and ``local_client`` replace the default
    clients (tests); the caller owns and closes them.
    """
    extra = None
    if mount is not None and mount != DEFAULT_MOUNT_NAME:
        extra = find_mount(config, mount)
        if extra is None:
            return [unknown_mount(config, mount)]
    run = DoctorRun(
        config=config,
        external_auth=config.ai.external_auth if extra is None else extra.external_auth,
        mount=extra,
        base_url=base_url,
        local_url=local_url,
    )

    check_mounts(run)
    usable = check_external_auth(run)
    if extra is not None:
        check_admin_tokens(run)
    check_production_opt_in(run)
    if not usable:
        run.add("warn", "idp", f"{_SKIPPED}: external_auth is missing or invalid")
        return run.diagnostics

    check_public_paths(run)

    with _client(idp_client, _build_idp_client) as client:
        check_idp(run, client)

    if base_url:
        with (
            _client(probe_client, _build_probe_client) as client,
            _client(local_client, _build_local_client) as local,
        ):
            check_base_url(run, client, local)
    return run.diagnostics


def _build_idp_client() -> httpx.Client:
    return build_routed_httpx_client(
        profile=EGRESS_PROFILE_AUTH,
        timeout=IDP_TIMEOUT_SECONDS,
        follow_redirects=False,
    )


def _build_probe_client() -> httpx.Client:
    return httpx.Client(timeout=PROBE_TIMEOUT_SECONDS, follow_redirects=False)


def _build_local_client() -> httpx.Client:
    # trust_env=False: a loopback request must not go through an ambient proxy.
    return httpx.Client(
        timeout=PROBE_TIMEOUT_SECONDS, follow_redirects=False, trust_env=False
    )


def _client(injected: httpx.Client | None, build: Callable[[], httpx.Client]):
    """Context manager that closes a client built here, never an injected one."""
    if injected is not None:
        return contextlib.nullcontext(injected)
    return build()

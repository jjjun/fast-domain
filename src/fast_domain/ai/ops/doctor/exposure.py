"""The exposure check of ``ai.doctor`` (``--base-url``)."""

from __future__ import annotations

import secrets
from typing import Any
from urllib.parse import urlsplit

import httpx

from fast_domain.ai.api.guard_log import loggable
from fast_domain.ai.config import is_loopback_host
from fast_domain.ai.ops.doctor.common import (
    DoctorRun,
    is_http_url,
    join_paths,
    url_origin,
)


def _get_anonymous(client: httpx.Client, url: str) -> httpx.Response:
    """GET ``url`` without credentials; a cookie set by an earlier probe is dropped."""
    client.cookies.clear()
    return client.get(url, follow_redirects=False)


def _exposure_probes(
    config: Any, mcp_path: str, nonce: str
) -> tuple[list[str], list[str]]:
    """Return ``(other, near_misses)``: the paths to probe, none of them public.

    ``other`` are paths a forwarder must not pass. ``near_misses`` are paths a
    rule that is a prefix or a suffix match of the MCP path (of the mount being
    checked) would pass. Paths under a mount are not probed: the same guard
    serves them.
    """
    name = f"ai-doctor-probe-{nonce}"
    other = [f"/{name}"]
    segments = [segment for segment in mcp_path.split("/") if segment]
    if len(segments) > 1:
        other.append("/" + "/".join([*segments[:-1], name]))
    other += [
        url for url in (config.openapi_url, config.docs_url, config.redoc_url) if url
    ]
    near_misses = [f"{mcp_path}-{name}", f"/{name}{mcp_path}"]
    return other, near_misses


def check_exposure(
    run: DoctorRun, base: str, client: httpx.Client, local_client: httpx.Client
) -> None:
    """Check that the public host forwards the public paths and nothing else.

    A probe is forwarded when the public host answers it with the status and the
    bytes the server itself answers at ``local_url``. The error bodies of the
    server are static, so an unknown path answers the same bytes locally and
    through a forwarder that passes it.
    """
    config = run.config
    local_url = run.local_url
    if local_url is None:
        local_url = f"http://127.0.0.1:{config.server_port or '8110'}"
    if not is_http_url(local_url):
        run.add(
            "fail",
            "local-url",
            f"--local-url must be an absolute http(s) URL, got {loggable(local_url)}",
        )
        return
    local_base = local_url.rstrip("/")

    base_origin = url_origin(base)
    resource_origin = url_origin(run.external_auth.resource)
    if base_origin != resource_origin:
        run.add(
            "hint",
            "exposure",
            f"not checked: --base-url origin {base_origin} differs from the "
            f"resource origin {resource_origin}, so it is not the public host",
        )
        return
    if is_loopback_host(urlsplit(base).hostname) or base_origin == url_origin(
        local_base
    ):
        run.add(
            "hint",
            "exposure",
            f"not checked: --base-url {base_origin} is the server itself, not a "
            "forwarder in front of it; pass the public base URL to check exposure",
        )
        return

    other, near_misses = _exposure_probes(config, run.mcp_path, secrets.token_hex(8))
    local_responses: dict[str, httpx.Response] = {}
    for path in other + near_misses:
        try:
            local_responses[path] = _get_anonymous(local_client, f"{local_base}{path}")
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            run.add(
                "warn",
                "exposure",
                f"not checked: the server is not reachable at {local_base} "
                f"(GET {path} failed: {type(exc).__name__}); run the doctor on "
                "the server host or pass --local-url",
            )
            return

    usable = 0
    forwarded_other: list[str] = []
    forwarded_near: list[str] = []
    for path in other + near_misses:
        local = local_responses[path]
        if not local.content:
            continue
        usable += 1
        try:
            public = _get_anonymous(client, f"{base}{path}")
        except (httpx.HTTPError, httpx.InvalidURL):
            continue
        if public.status_code == local.status_code and public.content == local.content:
            shown = f"{path} (HTTP {public.status_code})"
            (forwarded_other if path in other else forwarded_near).append(shown)

    forwarded = ", ".join(forwarded_other + forwarded_near)
    if forwarded_other:
        run.add(
            "fail",
            "exposure",
            f"{base} forwards more than the public paths; anonymous GET "
            f"returned the response of the server for: {forwarded}; restrict "
            f"the forwarder to exactly {join_paths(run.public_list)}",
        )
    elif forwarded_near:
        run.add(
            "warn",
            "exposure",
            f"the forwarder rule matches more than the exact MCP path {run.mcp_path} "
            f"(a prefix or a suffix): {forwarded}; anchor the rule to exactly "
            f"{join_paths(run.public_list)}",
        )
    elif usable:
        run.add(
            "ok",
            "exposure",
            f"{usable} other path(s) probed through {base} without getting the "
            "response of the server",
        )
    else:
        run.add(
            "warn",
            "exposure",
            "not checked: the server answered every probe with an empty body",
        )

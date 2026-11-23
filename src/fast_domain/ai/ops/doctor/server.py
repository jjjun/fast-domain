"""The checks of ``ai.doctor`` against this server (``--base-url``)."""

from __future__ import annotations

from urllib.parse import urlsplit

import httpx

from fast_domain.ai.api.guard_log import loggable
from fast_domain.ai.api.protected_resource import metadata_path, metadata_url
from fast_domain.ai.ops.doctor.common import (
    DoctorRun,
    get_json_object,
    is_http_url,
    url_origin,
)
from fast_domain.ai.ops.doctor.exposure import check_exposure


def check_base_url(
    run: DoctorRun, client: httpx.Client, local_client: httpx.Client
) -> None:
    base_url = run.base_url
    if not is_http_url(base_url):
        run.add(
            "fail",
            "base-url",
            f"--base-url must be an absolute http(s) URL, got {loggable(base_url)}",
        )
        return
    base = base_url.rstrip("/")
    _check_metadata_route(run, base, client)
    _check_challenge(run, base, client)
    _check_base_url_origin(run, base)
    check_exposure(run, base, client, local_client)


def _check_metadata_route(run: DoctorRun, base: str, client: httpx.Client) -> None:
    external_auth = run.external_auth
    url = f"{base}{metadata_path(external_auth)}"
    document, note = get_json_object(client, url)
    if document is None:
        run.add("fail", "metadata route", f"GET {url} failed ({note})")
        return
    problems = []
    if document.get("resource") != external_auth.resource:
        problems.append(
            f"resource is {loggable(document.get('resource'))}, "
            f"expected {loggable(external_auth.resource)}"
        )
    if document.get("authorization_servers") != [external_auth.issuer]:
        problems.append(
            f"authorization_servers is {loggable(document.get('authorization_servers'))}, "
            f"expected {loggable([external_auth.issuer])}"
        )
    if problems:
        run.add("fail", "metadata route", f"GET {url}: " + "; ".join(problems))
        return
    run.add(
        "ok",
        "metadata route",
        f"GET {url} returned the expected resource and authorization_servers",
    )


def _is_slash_redirect(response: httpx.Response, path: str) -> bool:
    """Whether ``response`` redirects ``path`` to ``path`` plus a trailing slash.

    A forwarder, or a server older than the exact-path route, answers a request
    for the mount path without the trailing slash with a redirect. Only that one
    hop is followed, and always against the probed origin, so the probe never
    leaves the base URL.
    """
    if response.status_code not in (307, 308) or path.endswith("/"):
        return False
    location = response.headers.get("location", "")
    try:
        return urlsplit(location).path == f"{path}/"
    except ValueError:
        return False


def _check_challenge(run: DoctorRun, base: str, client: httpx.Client) -> None:
    path = run.mcp_path
    url = f"{base}{path}"
    expected = f'resource_metadata="{metadata_url(run.external_auth)}"'
    redirected = False
    try:
        response = client.post(url)
        if _is_slash_redirect(response, path):
            redirected = True
            url = f"{url}/"
            response = client.post(url)
    except (httpx.HTTPError, httpx.InvalidURL) as exc:
        run.add(
            "fail",
            "challenge",
            f"anonymous POST {url} failed ({type(exc).__name__})",
        )
        return

    header = response.headers.get("www-authenticate", "")
    if response.status_code == 401 and expected in header:
        if redirected:
            run.add(
                "warn",
                "challenge",
                f"anonymous POST {base}{path} was redirected to {path}/, where "
                f"{url} returned 401 with the expected resource_metadata; the "
                "app answers the exact path without a redirect, so the redirect "
                "comes from a forwarder or an older server version, and a "
                "client that does not follow redirects would fail",
            )
            return
        run.add(
            "ok",
            "challenge",
            f"anonymous POST {url} returned 401 with the expected resource_metadata",
        )
        return
    run.add(
        "fail",
        "challenge",
        f"anonymous POST {url} returned HTTP {response.status_code} with "
        f"WWW-Authenticate {loggable(header)}; expected 401 containing {expected}",
    )


def _check_base_url_origin(run: DoctorRun, base: str) -> None:
    resource_origin = url_origin(run.external_auth.resource)
    base_origin = url_origin(base)
    if base_origin == resource_origin:
        run.add("ok", "base-url origin", "--base-url has the origin of resource")
        return
    run.add(
        "warn",
        "base-url origin",
        f"--base-url origin {base_origin} differs from the resource origin "
        f"{resource_origin}; the probe proves the app but not the public route",
    )

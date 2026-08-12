"""Environment handling for fast-domain-owned egress subprocesses."""

from __future__ import annotations

import os
from collections.abc import Mapping
from urllib.parse import quote

from fast_domain.egress.policy import resolve_profile
from fast_domain.egress.proxy import resolve_egress_proxy


def build_subprocess_egress_env(
    profile_name: str, base: Mapping[str, str] | None = None
) -> dict[str, str] | None:
    """Build a child environment with the named profile's proxy when configured."""
    resolved = resolve_egress_proxy(resolve_profile(profile_name))
    if resolved is None:
        return None
    proxy_url = resolved.server
    if resolved.username is not None:
        userinfo = quote(resolved.username, safe="")
        password = quote(resolved.password or "", safe="")
        proxy_url = proxy_url.replace("://", f"://{userinfo}:{password}@", 1)
    environment = dict(os.environ if base is None else base)
    environment.update(
        {
            "HTTP_PROXY": proxy_url,
            "HTTPS_PROXY": proxy_url,
            "http_proxy": proxy_url,
            "https_proxy": proxy_url,
        }
    )
    return environment

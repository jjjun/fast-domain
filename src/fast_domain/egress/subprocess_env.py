"""Environment handling for fast-domain-owned egress subprocesses."""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from urllib.parse import quote

from fast_domain.egress.policy import resolve_profile
from fast_domain.egress.proxy import resolve_egress_proxy

# Variables safe to hand to egress child processes (yt-dlp and the ffmpeg/node
# processes it spawns). This is deliberately narrow: it must never leak the
# API/worker process's database URL, auth secrets, or API keys into an
# external tool's process tree.
_ALLOWED_ENV_KEYS = frozenset(
    {
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "HOME",
        "USERPROFILE",
        "TMP",
        "TEMP",
        "TMPDIR",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
        "NO_PROXY",
        "no_proxy",
        "PYTHONIOENCODING",
        "PYTHONUTF8",
    }
)
_PROXY_ENV_KEYS = frozenset(
    {
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "FTP_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "ftp_proxy",
        "NO_PROXY",
        "no_proxy",
    }
)


def _allowlisted_env(
    source: Mapping[str, str], extra_keys: Iterable[str]
) -> dict[str, str]:
    keys = _ALLOWED_ENV_KEYS | set(extra_keys)
    return {key: value for key, value in source.items() if key in keys}


def build_subprocess_env(
    base: Mapping[str, str] | None = None,
    *,
    extra_keys: Iterable[str] = (),
) -> dict[str, str]:
    """Build an allowlisted child environment without any proxy settings."""
    environment = _allowlisted_env(os.environ if base is None else base, extra_keys)
    for key in _PROXY_ENV_KEYS:
        environment.pop(key, None)
    return environment


def build_subprocess_egress_env(
    profile_name: str,
    base: Mapping[str, str] | None = None,
    *,
    extra_keys: Iterable[str] = (),
) -> dict[str, str]:
    """Build an allowlisted child environment with the named profile's proxy when configured."""
    environment = _allowlisted_env(
        os.environ if base is None else base, extra_keys
    )
    resolved = resolve_egress_proxy(resolve_profile(profile_name))
    if resolved is None:
        return environment
    proxy_url = resolved.server
    if resolved.username is not None:
        userinfo = quote(resolved.username, safe="")
        password = quote(resolved.password or "", safe="")
        proxy_url = proxy_url.replace("://", f"://{userinfo}:{password}@", 1)
    environment.pop("NO_PROXY", None)
    environment.pop("no_proxy", None)
    environment.update(
        {
            "HTTP_PROXY": proxy_url,
            "HTTPS_PROXY": proxy_url,
            "http_proxy": proxy_url,
            "https_proxy": proxy_url,
        }
    )
    return environment

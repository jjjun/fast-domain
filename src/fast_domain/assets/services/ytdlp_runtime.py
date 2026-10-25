"""Adapter from the assets feature's configuration to `fast_domain.ytdlp`.

`fast_domain.ytdlp` reads no global state, so this module resolves what the
assets feature owns: the `youtube_download_*` settings, the `assets` egress
profile and the cached PO Token readiness probe.
"""

from __future__ import annotations

from fast_domain.assets.config import build_ytdlp_settings
from fast_domain.config import config as fast_domain_config
from fast_domain.egress.config import EGRESS_PROFILE_ASSETS
from fast_domain.egress.policy import resolve_profile
from fast_domain.egress.proxy import resolve_egress_proxy
from fast_domain.egress.subprocess_env import build_subprocess_egress_env
from fast_domain.info.runtime_tools import collect_po_token_provider_info
from fast_domain.ytdlp import ProxySpec, YtdlpClient


def build_ytdlp_client() -> YtdlpClient:
    """Build a client from the current config and `assets` egress profile.

    Raises `ProxyRequiredError` here, before any subprocess starts, when the
    profile requires a proxy that is not usable.
    """
    resolved_proxy = resolve_egress_proxy(resolve_profile(EGRESS_PROFILE_ASSETS))
    proxy = (
        None
        if resolved_proxy is None
        else ProxySpec(
            server=resolved_proxy.server,
            has_credentials=resolved_proxy.username is not None,
        )
    )
    return YtdlpClient(
        build_ytdlp_settings(fast_domain_config.assets),
        proxy=proxy,
        subprocess_env=build_subprocess_egress_env(EGRESS_PROFILE_ASSETS),
    )


def ensure_po_token_provider_ready() -> None:
    """Fail closed unless the PO Token provider plugin and server are `ok`."""
    tools = collect_po_token_provider_info()
    unavailable = [
        tool.name
        for tool in tools
        if tool.name.startswith("bgutil-ytdlp-pot-provider") and tool.status != "ok"
    ]
    if unavailable:
        raise RuntimeError(
            "PO Token support is enabled but unavailable: " + ", ".join(unavailable)
        )

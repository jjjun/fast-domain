"""Runtime environment overrides for named egress profiles."""

from __future__ import annotations

import os

from fast_domain.egress.config import EgressProfile
from fast_domain.runtime_env import parse_bool_env


def apply_egress_env_overrides(config) -> None:
    """Apply fixed per-profile proxy overrides without global inheritance."""
    if not hasattr(config, "egress"):
        return
    for name in ("assets", "auth"):
        prefix = f"FAST_DOMAIN_EGRESS_{name.upper()}_PROXY"
        proxy_url = os.getenv(f"{prefix}_URL")
        raw_proxy_required = os.getenv(f"{prefix}_REQUIRED")
        proxy_required = (
            parse_bool_env(f"{prefix}_REQUIRED", raw_proxy_required)
            if raw_proxy_required is not None
            else None
        )
        if proxy_url is None and proxy_required is None:
            continue
        profile = config.egress.profiles.get(name, EgressProfile())
        config.egress.profiles[name] = EgressProfile(
            proxy_url=proxy_url.strip() if proxy_url and proxy_url.strip() else profile.proxy_url,
            proxy_required=profile.proxy_required if proxy_required is None else proxy_required,
        )

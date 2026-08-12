"""Resolution of the configured egress profile."""

from __future__ import annotations

from fast_domain.egress.config import KNOWN_EGRESS_PROFILES, EgressProfile


def validate_profile_name(name: str) -> None:
    """Reject profile names outside the paths supported by fast-domain."""
    if name not in KNOWN_EGRESS_PROFILES:
        raise RuntimeError(f"unknown egress profile: {name}")


def resolve_profile(name: str) -> EgressProfile:
    """Return one complete named profile, defaulting to direct egress."""
    validate_profile_name(name)
    from fast_domain.config import config

    profile = config.egress.profiles.get(name, EgressProfile())
    if name == "assets":
        return EgressProfile(
            proxy_url=config.assets.external_fetch_proxy_url or profile.proxy_url,
            proxy_required=(
                config.assets.external_fetch_proxy_required or profile.proxy_required
            ),
        )
    return profile

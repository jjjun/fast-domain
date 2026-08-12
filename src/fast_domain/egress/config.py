"""Configuration types for explicitly named outbound egress paths."""

from __future__ import annotations

from dataclasses import dataclass, field

EGRESS_PROFILE_ASSETS = "assets"
EGRESS_PROFILE_AUTH = "auth"
KNOWN_EGRESS_PROFILES = frozenset({EGRESS_PROFILE_ASSETS, EGRESS_PROFILE_AUTH})


@dataclass
class EgressProfile:
    proxy_url: str | None = field(default=None, repr=False)
    proxy_required: bool = field(default=False)


@dataclass
class EgressConfig:
    profiles: dict[str, EgressProfile] = field(default_factory=dict)

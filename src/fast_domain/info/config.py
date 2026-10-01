"""Configuration for runtime info feature."""

from dataclasses import dataclass, field

from fast_domain.optional_dependencies import extra_is_available


@dataclass
class InfoConfig:
    """Feature settings for fast_domain.info."""

    enable: bool = field(default_factory=lambda: extra_is_available("auth"))
    router_path: str = field(default="fast_domain.info.api")

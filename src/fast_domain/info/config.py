"""Configuration for runtime info feature."""

from dataclasses import dataclass, field


@dataclass
class InfoConfig:
    """Feature settings for fast_domain.info."""

    # Keep current behavior: /info is available by default.
    enable: bool = field(default=True)
    router_path: str = field(default="fast_domain.info.api")

"""Database runtime policy configuration."""

from dataclasses import dataclass, field


@dataclass
class DatabaseConfig:
    """Database-related fast-domain runtime policies."""

    postgres_docker_auto_start: bool = field(default=False)
    postgres_docker_start_timeout: int = field(default=30)

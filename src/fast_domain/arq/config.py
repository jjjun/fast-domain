"""Arq Redis Pool configuration."""

from dataclasses import dataclass, field


@dataclass
class ArqConfig:
    """Arq Redis Pool configuration."""

    enable: bool = field(default=False)
    redis_host: str = field(default="localhost")
    redis_port: int = field(default=6379)
    redis_database: int = field(default=0)
    redis_docker_auto_start: bool = field(default=False)
    redis_docker_start_timeout: int = field(default=30)
    worker_module: str = field(default="fast_domain.arq.worker.WorkerSettings")
    cron_enabled: bool = field(default=False)
    definition_packages: str | list[str] | None = field(default=None)

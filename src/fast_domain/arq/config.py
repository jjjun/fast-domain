"""Arq Redis Pool configuration.

Redis 接続情報 (host / port / database) は :mod:`repom.config.redis` を
唯一の真実とする。 本 dataclass には arq 機能の有効化と Docker auto-start /
worker 構成だけを残し、 接続値は重複定義しない (issue #134)。
"""

from dataclasses import dataclass, field


@dataclass
class ArqConfig:
    """Arq worker / Docker auto-start configuration.

    Redis 接続パラメータ (host / port / database) は ``repom.config.config.redis``
    から取得する。 ``redis_docker_auto_start`` / ``redis_docker_start_timeout`` は
    fast-domain 側の lifespan 制御に必要なため引き続き保持する。
    """

    enable: bool = field(default=False)
    redis_docker_auto_start: bool = field(default=False)
    redis_docker_start_timeout: int = field(default=30)
    worker_module: str = field(default="fast_domain.arq.worker.WorkerSettings")
    cron_enabled: bool = field(default=True)
    definition_packages: str | list[str] | None = field(default=None)

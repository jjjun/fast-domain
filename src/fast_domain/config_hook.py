import os
from dataclasses import dataclass
from pathlib import Path

from repom.config_hooks.database import apply_database_env_overrides
from repom.config_hooks.pgadmin import apply_pgadmin_env_overrides
from repom.config_hooks.postgres import apply_postgres_env_overrides
from repom.config_hooks.redis import apply_redis_env_overrides
from repom.config_hooks.sqlite import apply_sqlite_env_overrides

from fast_domain.config_hooks.assets import apply_asset_env_overrides
from fast_domain.config_hooks.auth import apply_auth_rs256_config
from fast_domain.config_hooks.docker_autostart import (
    apply_docker_autostart_env_overrides,
)
from fast_domain.config_hooks.model import apply_model_settings
from fast_domain.config_hooks.server import apply_server_env_overrides


def _apply_repom_env_overrides(config: dataclass) -> None:
    """Apply repom runtime env overrides after fast-domain defaults."""
    if getattr(config, "package_name", None) != "repom":
        return

    apply_database_env_overrides(config)
    apply_postgres_env_overrides(config)
    apply_pgadmin_env_overrides(config)
    apply_redis_env_overrides(config)
    apply_sqlite_env_overrides(config)


def hook_config(config: dataclass) -> dataclass:
    """設定フック関数 - fast-domain及びrepomの設定を統合管理

    このフックはfast-domainのルートディレクトリをroot_pathに設定することで、
    repomを含む全ての設定パスをfast-domain配下に統一します。

    結果:
    - repomのDB: /data/repom/db.*.sqlite3
    - repomのバックアップ: /data/repom/backups/
    - fast-domainのアップロード: /data/fast_domain/uploads/

    認証モデルの登録:
    - fast_domain.auth を無条件で model_locations に追加
    - これによりrepom側でもUserモデルが認識され、テーブル作成・マイグレーションが可能

    Args:
        config: FastDomainConfig または MineDbConfig インスタンス

    Returns:
        設定変更後のconfigインスタンス
    """
    # fast-domainのルートディレクトリ（config.pyから3階層上）
    root_path = Path(__file__).parent.parent.parent

    config.root_path = str(root_path)
    config.project_name = 'fast_domain'

    if config.package_name == 'fast_domain':
        config.auth.enable = True
        apply_auth_rs256_config(config)

        config.tasks.enable = True
        config.arq.enable = True
        config.assets.enable = True
        config.assets.youtube_download_enabled = True
        config.db.postgres_docker_auto_start = config.exec_env != "test"
        config.db.postgres_docker_start_timeout = 30
        config.arq.redis_docker_auto_start = True
        config.arq.redis_docker_start_timeout = 6
        # Redis 接続値は repom.config.redis に一本化 (issue #134)。
        # ポート変更は下の `config.redis.port` 行のみで完結する。

        # Worker 起動時の上書き用（invoke task から env で指定可能）
        env_worker_module = os.getenv("FAST_DOMAIN_ARQ_WORKER_MODULE")
        if env_worker_module:
            config.arq.worker_module = env_worker_module

        env_cron_enabled = os.getenv("FAST_DOMAIN_ARQ_CRON_ENABLED")
        if env_cron_enabled is not None:
            config.arq.cron_enabled = env_cron_enabled.strip().lower() in {
                "1",
                "true",
                "yes",
                "on",
            }
    elif config.package_name == 'repom':
        # テスト時は SQLite、それ以外は PostgreSQL
        config.db_type = 'sqlite' if config.exec_env == 'test' else 'postgres'
        # config.db_type = 'sqlite'
        config.db_name = "fast_domain"

        # PostgreSQL
        config.postgres.container.container_name = "fast_domain_postgres"
        config.postgres.container.host_port = 5434
        config.postgres.port = 5434
        # config.postgres.user = 'fast_domain'  # 必要に応じて
        # config.postgres.password = 'your_password'  # 必要に応じて

        # pgAdmin
        config.pgadmin.container.enabled = True
        config.pgadmin.container.container_name = "fast_domain_pgadmin"
        config.pgadmin.container.host_port = 5052
        # config.pgadmin.email = 'admin@fast-domain.local'
        # config.pgadmin.password = 'secure_password'

        # Redis
        config.redis.container.container_name = "fast_domain_redis"
        config.redis.port = 6381
        # config.redis.password = 'your_redis_password'  # 必要に応じて

    apply_server_env_overrides(config)
    apply_asset_env_overrides(config)
    apply_docker_autostart_env_overrides(config)
    _apply_repom_env_overrides(config)
    apply_model_settings(config)

    return config


def hook_config_runtime_check(config: dataclass) -> dataclass:
    """SQLite-backed standalone runtime check 用の設定フック。"""
    config = hook_config(config)

    if config.package_name == 'fast_domain':
        config.assets.enable = True
        config.tasks.enable = False
        config.arq.enable = False
        config.db.postgres_docker_auto_start = False
        config.arq.redis_docker_auto_start = False
        config.arq.cron_enabled = False
        config.model_locations = []
        apply_model_settings(config)
    elif config.package_name == 'repom':
        config.db_type = 'sqlite'
        config.pgadmin.container.enabled = False

    return config

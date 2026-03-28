from dataclasses import dataclass
from pathlib import Path
import os


def apply_model_settings(config: dataclass) -> None:
    """モデル関連の共通設定を適用（fast-domain & repom共通）

    この関数はfast-domainとrepomで共通して使用するモデル設定を適用します。
    将来的にドメインモデルを実装する際の準備として、model_locationsを設定しています。

    Args:
        config: FastDomainConfig または MineDbConfig インスタンス
    """
    # モデル検索パス
    # FastDomainConfig は feature 宣言ベースで解決し、
    # その他の config は従来の最小互換（auth/invoke/assets）を維持する。
    if hasattr(config, 'model_locations'):
        if hasattr(config, 'get_model_locations') and callable(getattr(config, 'get_model_locations')):
            config.model_locations = config.get_model_locations()
        else:
            for location in [
                'fast_domain.auth',
                'fast_domain.invoke',
            ]:
                if location not in config.model_locations:
                    config.model_locations.append(location)
            if hasattr(config, 'assets') and config.assets.enable:
                if config.assets.model_location not in config.model_locations:
                    config.model_locations.append(config.assets.model_location)

    # インポート許可パッケージ
    if hasattr(config, 'allowed_package_prefixes'):
        config.allowed_package_prefixes.update({'src.', 'repom.', 'fast_domain.'})

    # 除外ディレクトリ
    if hasattr(config, 'model_excluded_dirs'):
        config.model_excluded_dirs.update({'base', 'mixin', '__pycache__'})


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
        config.tasks.enable = True
        config.arq.enable = True
        config.assets.enable = True
        config.arq.redis_docker_auto_start = True
        config.arq.redis_docker_start_timeout = 6
        config.arq.worker_module = "fast_domain.assets.tasks.arq_worker.WorkerSettings"
        config.arq.cron_enabled = False
        # Note: arq と repom は同じ Redis コンテナを共有します。
        # ポート番号を変更する場合は、両方を同じ値に設定してください。
        config.arq.redis_port = 6381  # repomと同じポート（Docker: 6381:6379）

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

    apply_model_settings(config)

    return config


def hook_config_runtime_check(config: dataclass) -> dataclass:
    """SQLite-backed standalone runtime check 用の設定フック。"""
    config = hook_config(config)

    if config.package_name == 'fast_domain':
        config.assets.enable = True
        config.tasks.enable = False
        config.arq.enable = False
        config.arq.redis_docker_auto_start = False
        config.arq.cron_enabled = False
        config.model_locations = []
        apply_model_settings(config)
    elif config.package_name == 'repom':
        config.db_type = 'sqlite'
        config.pgadmin.container.enabled = False

    return config

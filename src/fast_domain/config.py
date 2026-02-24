from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, List, Set


from fast_domain._.config_hook import Config, get_config_from_hook
from fast_domain.auth.config import AuthConfig
from fast_domain.invoke.config import TaskConfig


@dataclass
class ArqConfig:
    """Arq Redis Pool 設定

    Attributes:
        enable: Arq 機能を有効化
        redis_host: Redis サーバーのホスト
        redis_port: Redis サーバーのポート（config_hook.py で環境に応じて設定）
        redis_database: Redis データベース番号
        pool_min_size: 最小接続プール数（オプション）
        pool_max_size: 最大接続プール数（オプション）
        timeout: 接続タイムアウト（秒）
        redis_docker_auto_start: Redis を Docker で自動起動するか
        redis_docker_start_timeout: Redis 起動待機タイムアウト（秒）
    """

    enable: bool = field(default=False)
    redis_host: str = field(default="localhost")
    redis_port: int = field(default=6379)  # config_hook.py で環境に応じて上書き
    redis_database: int = field(default=0)
    pool_min_size: int | None = field(default=None)
    pool_max_size: int | None = field(default=None)
    timeout: int = field(default=10)
    redis_docker_auto_start: bool = field(default=False)
    redis_docker_start_timeout: int = field(default=30)


@dataclass
class FastDomainConfig(Config):
    package_name: str = field(default="fast_domain", init=False)

    # ルーティング定義ファイルを配置するディレクトリパス（Pythonパッケージ名）
    # 例: 'src.routes', 'src.api', ['src.routes', 'myapp.api']
    # 指定されたパッケージ配下の .py ファイルから router を自動的に読み込む
    router_paths: str | list[str] | None = field(default=None)

    # アプリケーションライフサイクルフックのインポートパス（'module:function' 形式）
    # 例: ['src.db.lifespan:database_lifespan', 'src.workers.arq_helper:redis_lifespan']
    # 配列の順序で起動処理を実行、終了処理は逆順（LIFO）で実行
    lifecycle_hooks: list[str] = field(default_factory=list)

    # 認証設定（AuthConfig に集約）
    auth: AuthConfig = field(default_factory=AuthConfig)

    # Arq Redis Pool 設定（ArqConfig に集約）
    arq: ArqConfig = field(default_factory=ArqConfig)

    # Invoke タスク設定（TaskConfig に集約）
    tasks: TaskConfig = field(default_factory=TaskConfig)

    # モデル自動インポート設定
    model_locations: List[str] = field(default_factory=list, init=False, repr=False)
    model_excluded_dirs: Set[str] = field(default_factory=set, init=False, repr=False)
    allowed_package_prefixes: Set[str] = field(default_factory=lambda: {'fast_domain.'}, init=False, repr=False)
    model_import_strict: bool = field(default=False, init=False, repr=False)

    _server_port: int = field(default=8110)

    _upload_path: str = field(default=None, init=False, repr=False)
    _upload_general_path: str = field(default=None, init=False, repr=False)

    def init(self) -> None:
        super().init()
        if self.auto_create_dirs:
            self._ensure_path_exists([
                self.upload_path,
                self.upload_general_path,
            ])

    @property
    def server_port(self) -> Optional[str]:
        """サーバーポート"""
        return self._get_or_default(
            '_server_port',
            str(self._server_port) if self._server_port else None,
        )

    @server_port.setter
    def server_port(self, value: Optional[int]):
        try:
            candidate = int(value)
        except (TypeError, ValueError) as exc:  # pragma: no cover - defensive branch
            raise ValueError("Server port must be an integer") from exc

        if not (0 < candidate < 65536):
            raise ValueError("Server port must be between 1 and 65535")

        self._server_port = value

    @property
    def upload_path(self) -> Optional[str]:
        """アップロードファイルの保存先ディレクトリ"""
        return self._get_or_default(
            '_upload_path',
            str(Path(self.data_path) / "uploads") if self.data_path else None,
        )

    @upload_path.setter
    def upload_path(self, value: Optional[str]):
        self._upload_path = value

    @property
    def upload_general_path(self) -> Optional[str]:
        """一般アップロードファイルの保存先ディレクトリ"""
        return self._get_or_default(
            '_upload_general_path',
            str(Path(self.upload_path) / "general") if self.upload_path else None,
        )

    @upload_general_path.setter
    def upload_general_path(self, value: Optional[str]):
        self._upload_general_path = value

    def get_router_paths(self) -> list[str]:
        """設定されているすべてのルーターパスをリストで取得

        認証機能が有効（auth.enable=True）の場合、
        'fast_domain.auth'を自動的に追加します。

        Invoke タスク機能が有効（tasks.enable=True）の場合、
        'fast_domain.invoke'を自動的に追加します。

        Returns:
            ルーターパス（Pythonパッケージ名）のリスト
        """
        paths = []

        if self.router_paths:
            if isinstance(self.router_paths, str):
                if ',' in self.router_paths:
                    paths = [s.strip() for s in self.router_paths.split(',') if s.strip()]
                else:
                    paths = [self.router_paths]
            else:
                paths = list(self.router_paths)

        # 認証機能が有効な場合、Auth routerを自動追加
        if self.auth.enable:
            auth_router = "fast_domain.auth"
            if auth_router not in paths:
                paths.append(auth_router)

        # Invoke タスク機能が有効な場合、Invoke routerを自動追加
        if self.tasks.enable:
            invoke_router = "fast_domain.invoke"
            if invoke_router not in paths:
                paths.append(invoke_router)

        return paths

    def add_router_path(self, path: str) -> None:
        """ルーターパスを追加

        Args:
            path: 追加するルーターパス（Pythonパッケージ名、例: 'src.routes'）

        Example:
            config.add_router_path('src.routes')
            config.add_router_path('myapp.api')
        """
        if not self.router_paths:
            self.router_paths = [path]
            return

        if isinstance(self.router_paths, str):
            if ',' in self.router_paths:
                self.router_paths = [s.strip() for s in self.router_paths.split(',')]
            else:
                self.router_paths = [self.router_paths]

        if path not in self.router_paths:
            self.router_paths.append(path)


# FastDomainConfigのインスタンス化と初期化
config = FastDomainConfig()

config.root_path = str(Path(__file__).parent.parent.parent)

# 環境変数からのフック適用
config = get_config_from_hook(config)

# 初期化（data_pathなどが自動的にroot_path配下に設定される）
config.init()

# モデルロードは各実行コンテキストで明示的に行う（Issue #011 対応）
# - サーバー起動時: FastAPI lifespan で自動ロード
# - Invoke タスク実行時: load_tasks_from_config() で自動ロード
# - CLIツール実行時: 各CLIツール内で明示的ロード
# - DBスクリプト: repom 側で明示的ロード（既に実装済み）
# - テスト実行時: conftest.py で明示的ロード（既に実装済み）

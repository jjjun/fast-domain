from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, List, Set


from fast_domain._.config_hook import Config, get_config_from_hook


@dataclass
class ArqConfig:
    """Arq Redis Pool 設定

    Attributes:
        enable: Arq 機能を有効化
        redis_host: Redis サーバーのホスト
        redis_port: Redis サーバーのポート
        redis_database: Redis データベース番号
        pool_min_size: 最小接続プール数（オプション）
        pool_max_size: 最大接続プール数（オプション）
        timeout: 接続タイムアウト（秒）
    """

    enable: bool = field(default=False)
    redis_host: str = field(default="localhost")
    redis_port: int = field(default=6379)
    redis_database: int = field(default=0)
    pool_min_size: int | None = field(default=None)
    pool_max_size: int | None = field(default=None)
    timeout: int = field(default=10)


@dataclass
class AuthConfig:
    """認証関連の設定を集約

    Attributes:
        enable: 認証機能を有効化
        user_model_location: Userモデルの場所（親プロジェクトで変更可能）
        secret_key: JWT署名キー（環境変数推奨）
        algorithm: JWT署名アルゴリズム
        access_token_expire_minutes: アクセストークン有効期限（分）
        backend: 認証バックエンド（"jwt", "cookie", "both"）
        enable_rbac: ロールベースアクセス制御を有効化
        default_user_role: 新規ユーザーのデフォルトロール
        allow_user_registration: ユーザー登録を許可
        require_email_verification: メール検証を必須化
        default_admin_email: 初期管理者のメールアドレス（create-admin コマンド用）
        default_admin_password: 初期管理者のパスワード（create-admin コマンド用）
        default_admin_role: 初期管理者のロール（create-admin コマンド用）
        base_path: 認証エンドポイントのベースパス（例: "/auth"）
    """

    # 基本設定
    enable: bool = field(default=False)
    user_model_location: str = field(default="fast_domain.auth")

    # JWT設定
    secret_key: str | None = field(default=None)
    algorithm: str = field(default="HS256")
    access_token_expire_minutes: int = field(default=30)
    backend: str = field(default="jwt")  # "jwt" or "cookie" or "both"

    # Transport設定（認証方法）
    # デフォルトで両方有効（APIクライアントとブラウザの両方に対応）
    enable_bearer: bool = field(default=True)   # Bearer認証（Authorizationヘッダー）
    enable_cookie: bool = field(default=True)   # Cookie認証（ブラウザ向け）

    # Cookie設定
    cookie_name: str = field(default="access_token")
    cookie_secure: bool = field(default=False)  # 本番環境では True（HTTPS必須）
    cookie_httponly: bool = field(default=True)  # XSS対策
    cookie_samesite: str = field(default="lax")  # CSRF対策（"lax", "strict", "none"）

    # RBAC設定
    enable_rbac: bool = field(default=True)
    default_user_role: str = field(default="user")

    # ユーザー登録設定
    allow_user_registration: bool = field(default=True)
    require_email_verification: bool = field(default=False)

    # 初期管理者ユーザー設定（create-admin コマンド用）
    default_admin_email: str = field(default="admin@a-yack.com")
    default_admin_password: str = field(default="admin")
    default_admin_role: str = field(default="admin")

    # パスワードハッシュ化アルゴリズム
    password_hash_scheme: str = field(default="argon2")  # "argon2" or "bcrypt"

    # エンドポイントパス設定
    base_path: str = field(default="/auth")

    @property
    def register_endpoint(self) -> str:
        """ユーザー登録エンドポイント"""
        return f"{self.base_path}/register"

    @property
    def login_endpoint(self) -> str:
        """ログインエンドポイント"""
        return f"{self.base_path}/login"

    @property
    def logout_endpoint(self) -> str:
        """ログアウトエンドポイント"""
        return f"{self.base_path}/logout"

    @property
    def me_endpoint(self) -> str:
        """現在のユーザー情報エンドポイント"""
        return f"{self.base_path}/me"

    @property
    def token_url(self) -> str:
        """BearerTransport用の相対パス（先頭の / を除く）"""
        return f"{self.base_path.lstrip('/')}/login"


@dataclass
class TaskConfig:
    """Invoke タスク統合の設定

    Attributes:
        enable: Invoke タスク機能を有効化（ルーター自動登録）
        task_directory: タスクファイルが配置されているディレクトリ（相対パスまたは絶対パス）
                       デフォルトは "tasks" (root_path/tasks)
        task_packages: タスクパッケージ名（複数指定可能、repom discovery 使用）
                      例: "myapp.tasks" または ["myapp.tasks", "shared.tasks"]
        recursive: サブディレクトリも再帰的に探索するか（デフォルト: True）
        namespace_name: 最上位の名前空間名（オプション）
        enable_tracking: タスクの実行状態を DB に記録するか（デフォルト: True）
        enable_message_logging: 標準出力/エラーを記録するか（デフォルト: True）
        check_duplicate: 重複実行をチェックするか（デフォルト: True）
        block_without_psutil: psutil なし時にブロックするか（デフォルト: True）
    """

    enable: bool = field(default=False)
    task_directory: str | None = field(default="tasks")  # 旧式（ディレクトリベース）
    task_packages: str | list[str] | None = field(default=None)  # 新式（パッケージベース、repom discovery）
    recursive: bool = field(default=True)
    namespace_name: str | None = field(default=None)
    enable_tracking: bool = field(default=True)
    enable_message_logging: bool = field(default=True)
    check_duplicate: bool = field(default=True)
    block_without_psutil: bool = field(default=True)

    def get_task_packages(self) -> list[str]:
        """タスクパッケージを取得（repom discovery 用）

        task_packages が設定されている場合はそれを使用。
        未設定の場合は空リストを返す（旧式の task_directory を使用）。

        Returns:
            タスクパッケージ名のリスト
        """
        from repom._.discovery import normalize_paths
        return normalize_paths(self.task_packages)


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


def apply_model_settings(config: dataclass) -> None:
    """モデル関連の共通設定を適用（fast-domain & repom共通）

    この関数はfast-domainとrepomで共通して使用するモデル設定を適用します。
    将来的にドメインモデルを実装する際の準備として、model_locationsを設定しています。

    Args:
        config: FastDomainConfig または MineDbConfig インスタンス
    """
    # モデル検索パス（将来のドメインモデル実装用）
    if hasattr(config, 'model_locations'):
        config.model_locations.extend([
            # 'src.models',
            'fast_domain.auth',
            'fast_domain.invoke',
        ])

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

    apply_model_settings(config)

    if config.package_name == 'fast_domain':
        config.auth.enable = True
        config.tasks.enable = True
        config.tasks.task_packages = ["fast_domain.tasks"]

    return config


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

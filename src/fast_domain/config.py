from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, List, Set

try:
    from _.ConfigHook import Config, get_config_from_hook
except ImportError:
    from fast_domain.config_hook import Config, get_config_from_hook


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

    # ユーザ管理・認証設定
    enable_auth: bool = field(default=False)  # 認証機能を有効化
    auth_user_model_location: str = field(default="fast_domain.auth")  # Userモデルの場所（親プロジェクトで変更可能）
    auth_secret_key: str | None = field(default=None)  # JWT署名キー（環境変数推奨）
    auth_algorithm: str = field(default="HS256")  # JWT署名アルゴリズム
    auth_access_token_expire_minutes: int = field(default=30)  # アクセストークン有効期限
    auth_backend: str = field(default="jwt")  # 認証バックエンド: "jwt" or "cookie" or "both"

    # ロールベースアクセス制御（RBAC）
    enable_rbac: bool = field(default=True)  # 認証有効時のロール機能
    default_user_role: str = field(default="user")  # 新規ユーザーのデフォルトロール

    # ユーザ登録設定
    allow_user_registration: bool = field(default=True)  # ユーザ登録を許可
    require_email_verification: bool = field(default=False)  # メール検証を必須化

    # 初期ユーザー作成設定（開発環境用）
    auth_create_default_user: bool = field(default=False)  # 起動時にデフォルトユーザーを作成
    auth_default_user_email: str = field(default="admin@localhost")  # デフォルトユーザーのメールアドレス
    auth_default_user_password: str = field(default="admin123")  # デフォルトユーザーのパスワード
    auth_default_user_role: str = field(default="admin")  # デフォルトユーザーのロール

    # モデル自動インポート設定
    _model_locations: List[str] = field(default_factory=lambda: [], init=False, repr=False)
    _model_excluded_dirs: Set[str] = field(default_factory=lambda: {}, init=False, repr=False)
    _allowed_package_prefixes: Set[str] = field(default_factory=lambda: {'fast_domain.'}, init=False, repr=False)
    _model_import_strict: bool = field(default=False, init=False, repr=False)

    _server_port: int = field(default=8110)

    _upload_path: str = field(default=None, init=False, repr=False)
    _upload_ani_video_path: str = field(default=None, init=False, repr=False)
    _upload_ani_wiki_path: str = field(default=None, init=False, repr=False)
    _upload_general_path: str = field(default=None, init=False, repr=False)

    def init(self) -> None:
        super().init()
        if self.auto_create_dirs:
            self._ensure_path_exists([
                self.upload_path,
                self.upload_ani_video_path,
                self.upload_ani_wiki_path,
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
    def upload_ani_video_path(self) -> Optional[str]:
        """アニメ動画アップロードファイルの保存先ディレクトリ"""
        return self._get_or_default(
            '_upload_ani_video_path',
            str(Path(self.upload_path) / "ani_video") if self.upload_path else None,
        )

    @upload_ani_video_path.setter
    def upload_ani_video_path(self, value: Optional[str]):
        self._upload_ani_video_path = value

    @property
    def upload_ani_wiki_path(self) -> Optional[str]:
        """アニメWikiアップロードファイルの保存先ディレクトリ"""
        return self._get_or_default(
            '_upload_ani_wiki_path',
            str(Path(self.upload_path) / "ani_wiki") if self.upload_path else None,
        )

    @upload_ani_wiki_path.setter
    def upload_ani_wiki_path(self, value: Optional[str]):
        self._upload_ani_wiki_path = value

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

    @property
    def model_locations(self) -> Optional[List[str]]:
        """モデルをインポートするパッケージ名のリスト"""
        return self._model_locations

    @model_locations.setter
    def model_locations(self, value: Optional[List[str]]):
        self._model_locations = value

    @property
    def model_excluded_dirs(self) -> Optional[Set[str]]:
        """モデル検索時に除外するディレクトリ名のセット"""
        return self._model_excluded_dirs

    @model_excluded_dirs.setter
    def model_excluded_dirs(self, value: Optional[Set[str]]):
        self._model_excluded_dirs = value

    @property
    def allowed_package_prefixes(self) -> Set[str]:
        """インポートを許可するパッケージのプレフィックスのセット（セキュリティ対策）"""
        return self._allowed_package_prefixes

    @allowed_package_prefixes.setter
    def allowed_package_prefixes(self, value: Set[str]):
        self._allowed_package_prefixes = value

    @property
    def model_import_strict(self) -> bool:
        """モデルインポート失敗時に例外を送出するか（デフォルト: False = 警告のみ）"""
        return self._model_import_strict

    @model_import_strict.setter
    def model_import_strict(self, value: bool):
        self._model_import_strict = value

    def get_router_paths(self) -> list[str]:
        """設定されているすべてのルーターパスをリストで取得

        Returns:
            ルーターパス（Pythonパッケージ名）のリスト
        """
        if not self.router_paths:
            return []

        if isinstance(self.router_paths, str):
            if ',' in self.router_paths:
                return [s.strip() for s in self.router_paths.split(',') if s.strip()]
            return [self.router_paths]
        return list(self.router_paths)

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

    認証機能が有効な場合、auth_user_model_location も model_locations に追加されます。

    Args:
        config: FastDomainConfig または MineDbConfig インスタンス
    """
    # モデル検索パス（将来のドメインモデル実装用）
    if hasattr(config, 'model_locations'):
        model_locations = ['src.models']

        # 認証が有効な場合、Userモデルを読み込む
        if hasattr(config, 'enable_auth') and config.enable_auth:
            if hasattr(config, 'auth_user_model_location'):
                model_locations.append(config.auth_user_model_location)

        config.model_locations = model_locations

    # インポート許可パッケージ
    if hasattr(config, 'allowed_package_prefixes'):
        config.allowed_package_prefixes = {'src.', 'repom.', 'fast_domain.'}

    # 除外ディレクトリ
    if hasattr(config, 'model_excluded_dirs'):
        config.model_excluded_dirs = {'base', 'mixin', '__pycache__'}


def hook_config(config: dataclass) -> dataclass:
    """設定フック関数 - fast-domain及びrepomの設定を統合管理

    このフックはfast-domainのルートディレクトリをroot_pathに設定することで、
    repomを含む全ての設定パスをfast-domain配下に統一します。

    結果:
    - repomのDB: /data/repom/db.*.sqlite3
    - repomのバックアップ: /data/repom/backups/
    - fast-domainのアップロード: /data/fast_domain/uploads/

    Args:
        config: FastDomainConfig または MineDbConfig インスタンス

    Returns:
        設定変更後のconfigインスタンス
    """
    # fast-domainのルートディレクトリ（config.pyから3階層上）
    root_path = Path(__file__).parent.parent.parent

    config.root_path = str(root_path)

    apply_model_settings(config)

    # 認証が有効で、初期ユーザー作成が有効な場合、Lifecycle Hook を自動登録
    if hasattr(config, 'enable_auth') and config.enable_auth:
        if hasattr(config, 'auth_create_default_user') and config.auth_create_default_user:
            default_user_hook = 'fast_domain.auth.lifespan:create_default_user_lifespan'
            if default_user_hook not in config.lifecycle_hooks:
                config.lifecycle_hooks.append(default_user_hook)

    # 初期化（data_pathなどが自動的にroot_path配下に設定される）
    config.init()

    return config


# FastDomainConfigのインスタンス化と初期化
config = FastDomainConfig()

config.root_path = str(Path(__file__).parent.parent.parent)

# モデル関連の共通設定を適用
apply_model_settings(config)

# 環境変数からのフック適用
config = get_config_from_hook(config)

config.init()

# モデルをロード(ルーター読み込み前に必要)
# repom の utility.load_models を使用
try:
    from repom.utility import load_models
    load_models()

    # 認証が有効な場合、Userモデルを確実に読み込む
    # Note: load_models() は __init__.py を自動的にインポートしないため、
    # 明示的にインポートしてUser モデルをSQLAlchemy に登録する
    if config.enable_auth:
        import importlib
        importlib.import_module(config.auth_user_model_location)
except ImportError:
    # repom がインストールされていない場合は何もしない
    pass

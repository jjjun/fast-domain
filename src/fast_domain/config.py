from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, List, Set

try:
    from _.ConfigHook import Config, get_config_from_hook
except ImportError:
    from fast_domain.config_hook import Config, get_config_from_hook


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
    """

    # 基本設定
    enable: bool = field(default=False)
    user_model_location: str = field(default="fast_domain.auth")

    # JWT設定
    secret_key: str | None = field(default=None)
    algorithm: str = field(default="HS256")
    access_token_expire_minutes: int = field(default=30)
    backend: str = field(default="jwt")  # "jwt" or "cookie" or "both"

    # RBAC設定
    enable_rbac: bool = field(default=True)
    default_user_role: str = field(default="user")

    # ユーザー登録設定
    allow_user_registration: bool = field(default=True)
    require_email_verification: bool = field(default=False)

    # 初期管理者ユーザー設定（create-admin コマンド用）
    default_admin_email: str = field(default="admin@localhost")
    default_admin_password: str = field(default="admin123")
    default_admin_role: str = field(default="admin")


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

    # モデル自動インポート設定
    _model_locations: List[str] = field(default_factory=lambda: [], init=False, repr=False)
    _model_excluded_dirs: Set[str] = field(default_factory=lambda: set(), init=False, repr=False)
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

    Args:
        config: FastDomainConfig または MineDbConfig インスタンス
    """
    # モデル検索パス（将来のドメインモデル実装用）
    if hasattr(config, 'model_locations'):
        config.model_locations.extend([
            'src.models',
            'fast_domain.auth'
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

    return config


# FastDomainConfigのインスタンス化と初期化
config = FastDomainConfig()

config.root_path = str(Path(__file__).parent.parent.parent)

# 環境変数からのフック適用
config = get_config_from_hook(config)

# 初期化（data_pathなどが自動的にroot_path配下に設定される）
config.init()

# モデルをロード(ルーター読み込み前に必要)
# repom の utility.load_models を使用
try:
    from repom.utility import load_models
    load_models()
except ImportError:
    # repom がインストールされていない場合は何もしない
    pass

"""認証機能の設定"""

from dataclasses import dataclass, field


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
    default_admin_email: str = field(default="admin@localhost")
    default_admin_password: str = field(default="admin123")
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

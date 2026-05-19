"""認証機能の設定"""

from dataclasses import dataclass, field

DEFAULT_AUTH_SECRET_KEY = "CHANGE_THIS_SECRET_KEY"
DEFAULT_ADMIN_PASSWORD = "admin123"
PRODUCTION_EXEC_ENVS = {"prod", "production"}


class AuthProductionConfigError(RuntimeError):
    """Raised when auth settings are unsafe for production."""


@dataclass
class AuthConfig:
    """認証関連の設定を集約

    Attributes:
        enable: 認証機能を有効化
        user_model_location: Userモデルの場所（親プロジェクトで変更可能）
        secret_key: JWT署名キー（環境変数推奨）
        algorithm: JWT署名アルゴリズム
        access_token_expire_minutes: アクセストークン有効期限（分）
        enable_bearer: Bearer認証（Authorization ヘッダー）を有効化
        enable_cookie: Cookie認証（ブラウザ向け）を有効化
        default_user_role: 新規ユーザーのデフォルトロール
        allow_user_registration: ユーザー登録を許可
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
    access_token_issuer: str | None = field(default=None)
    access_token_audience: str | list[str] = field(default_factory=lambda: ["fastapi-users:auth"])
    access_token_include_iat: bool = field(default=True)
    access_token_include_role: bool = field(default=False)
    private_key: str | None = field(default=None)
    public_key: str | None = field(default=None)
    key_id: str | None = field(default=None)
    jwks_enabled: bool = field(default=True)
    jwks_path: str = field(default="/.well-known/jwks.json")
    jwks_cache_control: str = field(default="public, max-age=300")

    # Transport設定（認証方法）
    # デフォルトで両方有効（APIクライアントとブラウザの両方に対応）
    enable_bearer: bool = field(default=True)   # Bearer認証（Authorizationヘッダー）
    enable_cookie: bool = field(default=True)   # Cookie認証（ブラウザ向け）

    # Cookie設定
    cookie_name: str = field(default="access_token")
    cookie_secure: bool = field(default=False)  # 本番環境では True（HTTPS必須）
    cookie_httponly: bool = field(default=True)  # XSS対策
    cookie_samesite: str = field(default="lax")  # CSRF対策（"lax", "strict", "none"）

    # ロール設定
    default_user_role: str = field(default="user")

    # ユーザー登録設定
    allow_user_registration: bool = field(default=True)
    allow_user_registration_in_production: bool = field(default=False)

    # 初期管理者ユーザー設定（create-admin コマンド用）
    default_admin_email: str = field(default="admin@localhost")
    default_admin_password: str = field(default="admin123")
    default_admin_role: str = field(default="admin")

    # パスワードハッシュ化アルゴリズム
    password_hash_scheme: str = field(default="argon2")  # "argon2" or "bcrypt"

    # Login rate limit settings
    login_rate_limit_enabled: bool = field(default=False)
    login_rate_limit_window_seconds: int = field(default=300)
    login_rate_limit_max_failed_by_email: int = field(default=10)
    login_rate_limit_max_failed_by_ip: int = field(default=50)
    login_rate_limit_max_failed_by_email_ip: int = field(default=5)
    login_rate_limit_store: str = field(default="memory")  # "memory" or "redis"
    login_rate_limit_redis_url: str | None = field(default=None)
    login_rate_limit_trust_forwarded_for: bool = field(default=False)
    login_rate_limit_detail: str = field(default="Too many login attempts. Please try again later.")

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

    @staticmethod
    def is_production_env(exec_env: str | None) -> bool:
        return (exec_env or "").strip().lower() in PRODUCTION_EXEC_ENVS

    def validate_production_safety(self, *, exec_env: str | None) -> None:
        """Fail fast when production auth settings are unsafe."""
        if not self.enable:
            return

        errors: list[str] = []

        if (
            self.enable_cookie
            and self.cookie_samesite.strip().lower() == "none"
            and not self.cookie_secure
        ):
            errors.append(
                "config.auth.cookie_secure must be True when "
                "config.auth.cookie_samesite='none'"
            )

        if not self.is_production_env(exec_env):
            if errors:
                raise AuthProductionConfigError("; ".join(errors))
            return

        asymmetric_algorithm = self.algorithm.upper().startswith("RS")

        if not asymmetric_algorithm and (
            not self.secret_key or self.secret_key == DEFAULT_AUTH_SECRET_KEY
        ):
            errors.append("config.auth.secret_key must be set in production")

        if asymmetric_algorithm:
            if not self.private_key:
                errors.append("config.auth.private_key must be set for RS* JWT algorithms")
            if not self.public_key:
                errors.append("config.auth.public_key must be set for RS* JWT algorithms")

        if self.enable_cookie and not self.cookie_secure:
            errors.append("config.auth.cookie_secure must be True in production")

        if self.allow_user_registration and not self.allow_user_registration_in_production:
            errors.append(
                "config.auth.allow_user_registration=True requires "
                "config.auth.allow_user_registration_in_production=True in production"
            )

        if errors:
            raise AuthProductionConfigError("; ".join(errors))

    def get_runtime_secret_key(self, *, exec_env: str | None) -> str:
        self.validate_production_safety(exec_env=exec_env)
        return self.secret_key or DEFAULT_AUTH_SECRET_KEY

    def validate_admin_password_for_environment(
        self,
        *,
        password: str,
        exec_env: str | None,
    ) -> None:
        if self.is_production_env(exec_env) and password == DEFAULT_ADMIN_PASSWORD:
            raise AuthProductionConfigError(
                "The default admin password is not allowed in production. "
                "Set config.auth.default_admin_password to a project-specific strong password."
            )

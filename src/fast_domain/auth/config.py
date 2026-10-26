"""認証機能の設定"""

from dataclasses import dataclass, field

from fast_domain.auth.mounts import (
    DEFAULT_SELF_DELETION_MAX_TOKEN_AGE_SECONDS,
    GoogleSignupProfile,
    ResolvedAuthMount,
    TenantMount,
)
from fast_domain.auth.mounts import find_tenant_mount as _find_tenant_mount
from fast_domain.auth.mounts import resolve_all_mounts as _resolve_all_mounts
from fast_domain.auth.mounts import resolve_default_mount as _resolve_default_mount
from fast_domain.auth.mounts import (
    resolve_google_signup_profiles as _resolve_google_signup_profiles,
)
from fast_domain.auth.mounts import resolve_mount as _resolve_mount
from fast_domain.auth.mounts import resolve_mount_for_path as _resolve_mount_for_path
from fast_domain.auth.mounts import resolve_tenant_mount as _resolve_tenant_mount
from fast_domain.auth.validation import ConfigIssue, collect_auth_config_issues

DEFAULT_AUTH_SECRET_KEY = "CHANGE_THIS_SECRET_KEY"
DEFAULT_ADMIN_PASSWORD = "admin123"


class AuthProductionConfigError(RuntimeError):
    """Raised when auth settings are unsafe for production."""

    def __init__(self, message: str, *, issues: list[ConfigIssue] | None = None) -> None:
        super().__init__(message)
        self.issues: list[ConfigIssue] = issues if issues is not None else []


@dataclass
class AuthConfig:
    """認証関連の設定を集約

    Attributes:
        enable: 認証機能を有効化
        secret_key: CSRF 署名用シークレット（環境変数推奨）。FastAPI Users の
            manager 基底クラスで必須。HS* 構成では JWT 署名にも使用
        algorithm: JWT署名アルゴリズム
        access_token_expire_minutes: アクセストークン有効期限（分）
        enable_bearer: Bearer認証（Authorization ヘッダー）を有効化
        enable_cookie: Cookie認証（ブラウザ向け）を有効化
        default_user_role: 新規ユーザーのデフォルトロール
        allow_user_registration: ユーザー登録を許可
        allow_self_deletion: ユーザーが自分のアカウントを削除することを許可
        self_deletion_max_token_age_seconds: DELETE {base_path}/me が受け付けるアクセストークンの
            発行 (iat) からの最大経過秒数（既定 600）。これより古い、または iat のない
            トークンは 403 REAUTHENTICATION_REQUIRED になる。TenantMount で未指定なら
            この値を継承する
        allow_password_login: パスワードログイン（POST {base_path}/login）をマウントする
        default_admin_email: 初期管理者のメールアドレス（create-admin コマンド用）
        default_admin_password: 初期管理者のパスワード（create-admin コマンド用）
        default_admin_role: 初期管理者のロール（create-admin コマンド用）
        base_path: 認証エンドポイントのベースパス（例: "/auth"）
        tenant: 既存のグローバル認証マウント（base_path）が扱うテナント名
    """

    # 基本設定
    enable: bool = field(default=False)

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
    cookie_secure: bool = field(default=True)  # 本番環境では True（HTTPS必須）
    cookie_httponly: bool = field(default=True)  # XSS対策
    cookie_samesite: str = field(default="lax")  # CSRF対策（"lax", "strict", "none"）
    csrf_enabled: bool = field(default=True)
    csrf_cookie_name: str = field(default="csrf_token")
    csrf_trusted_origins: list[str] = field(default_factory=list)
    csrf_token_ttl_seconds: int = field(default=900)
    csrf_trust_forwarded_origin: bool = field(default=False)

    # ロール設定
    default_user_role: str = field(default="user")

    # ユーザー登録設定
    allow_user_registration: bool = field(default=False)
    allow_user_registration_in_production: bool = field(default=False)

    # Google ID token sign-in settings
    google_client_id: str | None = field(default=None)
    google_client_secret: str | None = field(default=None)
    google_token_endpoint: str = field(default="https://oauth2.googleapis.com/token")
    google_allowed_redirect_uris: list[str] = field(default_factory=list)
    google_allowed_domains: list[str] = field(default_factory=list)
    google_require_nonce: bool = field(default=False)
    google_require_pkce: bool = field(default=False)
    google_jwks_url: str = field(default="https://www.googleapis.com/oauth2/v3/certs")
    google_jwks_cache_seconds: int = field(default=3600)
    google_signup_profiles: list[GoogleSignupProfile] = field(default_factory=list)

    # 初期管理者ユーザー設定（create-admin コマンド用）
    default_admin_email: str = field(default="admin@localhost")
    default_admin_password: str | None = field(default=None)
    default_admin_role: str = field(default="admin")

    # パスワードハッシュ化アルゴリズム

    # Rate limit settings
    login_rate_limit_enabled: bool = field(default=True)
    login_rate_limit_window_seconds: int = field(default=300)
    login_rate_limit_max_failed_by_email: int = field(default=10)
    login_rate_limit_max_failed_by_ip: int = field(default=50)
    login_rate_limit_max_failed_by_email_ip: int = field(default=5)
    login_rate_limit_max_failed_by_device: int = field(default=5)
    rate_limit_store: str = field(default="memory")  # "memory" or "redis"
    rate_limit_redis_url: str | None = field(default=None)
    login_rate_limit_trust_forwarded_for: bool = field(default=False)
    login_rate_limit_detail: str = field(default="Too many login attempts. Please try again later.")
    registration_rate_limit_enabled: bool = field(default=False)
    registration_rate_limit_limit: int = field(default=5)
    registration_rate_limit_window_seconds: int = field(default=3600)
    login_device_cookie_enabled: bool = field(default=True)
    login_device_cookie_name: str = field(default="login_device_cookie")
    login_device_cookie_max_age_seconds: int = field(default=2592000)

    # エンドポイントパス設定
    base_path: str = field(default="/auth")

    # テナント設定
    tenant: str = field(default="default")
    tenant_mounts: list[TenantMount] = field(default_factory=list)
    allow_self_deletion: bool = field(default=False)
    self_deletion_max_token_age_seconds: int = field(
        default=DEFAULT_SELF_DELETION_MAX_TOKEN_AGE_SECONDS
    )
    allow_password_login: bool = field(default=True)
    user_deletion_hooks: list[str] = field(default_factory=list)

    def resolve_default_mount(self) -> ResolvedAuthMount:
        """Return the effective settings for the default tenant mount."""
        return _resolve_default_mount(self)

    def resolve_tenant_mount(self, mount: TenantMount) -> ResolvedAuthMount:
        """Return the effective settings for one configured ``TenantMount``."""
        return _resolve_tenant_mount(self, mount)

    def resolve_all_mounts(self) -> list[ResolvedAuthMount]:
        """Return the default mount followed by every configured tenant mount."""
        return _resolve_all_mounts(self)

    def find_tenant_mount(self, tenant: str) -> TenantMount | None:
        """Return the configured ``TenantMount`` named ``tenant``, if any."""
        return _find_tenant_mount(self, tenant)

    def resolve_mount_for_path(self, path: str) -> ResolvedAuthMount | None:
        """Return the mount whose base_path is a path-segment prefix of ``path``, if any."""
        return _resolve_mount_for_path(self, path)

    def resolve_mount(self, tenant: str | None = None) -> ResolvedAuthMount:
        """Return the effective mount settings for ``tenant`` (default: the default tenant)."""
        return _resolve_mount(self, tenant)

    def resolve_google_signup_profiles(self) -> list[GoogleSignupProfile]:
        """Return all Google profiles, including tenant-mount declarations."""
        return _resolve_google_signup_profiles(self)

    @staticmethod
    def is_production_env(exec_env: str | None) -> bool:
        from repom.exec_env import is_prod_exec_env

        return is_prod_exec_env(exec_env or "")

    def validate_production_safety(self, *, exec_env: str | None) -> None:
        """Fail fast when production auth settings are unsafe.

        Thin wrapper around ``collect_auth_config_issues()``: see
        ``fast_domain.auth.validation`` for the per-category checks.
        """
        issues = collect_auth_config_issues(self, exec_env=exec_env)
        if issues:
            raise AuthProductionConfigError(
                "; ".join(issue.message for issue in issues), issues=issues
            )

    def get_runtime_secret_key(self, *, exec_env: str | None) -> str:
        """Return ``secret_key`` without re-running production validation.

        ``configure_auth()`` is the single runtime validation point; this is
        called per request (e.g. from ``get_user_manager``), so it only
        checks that a secret key is present.
        """
        if not self.secret_key:
            raise AuthProductionConfigError("config.auth.secret_key must be set")
        return self.secret_key

    def validate_admin_password_for_environment(
        self,
        *,
        password: str,
        exec_env: str | None,
    ) -> None:
        if password == DEFAULT_ADMIN_PASSWORD:
            raise AuthProductionConfigError(
                "The default admin password is not allowed. "
                "Set config.auth.default_admin_password to a project-specific strong password."
            )

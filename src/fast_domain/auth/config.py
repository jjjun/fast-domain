"""認証機能の設定"""

from dataclasses import dataclass, field

from fast_domain.auth.normalization import normalize_tenant
from fast_domain.auth.validation import ConfigIssue, collect_auth_config_issues

DEFAULT_AUTH_SECRET_KEY = "CHANGE_THIS_SECRET_KEY"
DEFAULT_ADMIN_PASSWORD = "admin123"
PRODUCTION_EXEC_ENVS = {"prod", "production"}


class AuthProductionConfigError(RuntimeError):
    """Raised when auth settings are unsafe for production."""

    def __init__(self, message: str, *, issues: list[ConfigIssue] | None = None) -> None:
        super().__init__(message)
        self.issues: list[ConfigIssue] = issues if issues is not None else []


@dataclass
class GoogleSignupProfile:
    """Configuration for one exact-path Google ID token sign-in mount."""

    path: str
    allow_signup: bool
    signup_role: str | None = None
    client_id: str | None = None
    client_secret: str | None = None
    allowed_redirect_uris: list[str] | None = None
    allow_signup_in_production: bool = False
    sign_in_roles: frozenset[str] | None = None
    tenant: str | None = None

    def effective_client_id(self, auth: "AuthConfig") -> str | None:
        return self.client_id if self.client_id is not None else auth.google_client_id

    def effective_client_secret(self, auth: "AuthConfig") -> str | None:
        return (
            self.client_secret
            if self.client_secret is not None
            else auth.google_client_secret
        )

    def effective_allowed_redirect_uris(self, auth: "AuthConfig") -> list[str]:
        return (
            self.allowed_redirect_uris
            if self.allowed_redirect_uris is not None
            else auth.google_allowed_redirect_uris
        )

    def effective_signup_role(self, auth: "AuthConfig") -> str:
        return self.signup_role if self.signup_role is not None else auth.default_user_role

    def effective_tenant(self, auth: "AuthConfig") -> str:
        return self.tenant if self.tenant is not None else auth.tenant


@dataclass
class TenantMount:
    """Configuration for one tenant-scoped auth mount.

    The default auth mount is described by the top-level ``AuthConfig`` fields
    (``base_path``, ``access_token_audience``, ``cookie_name``, etc.) and named
    by ``AuthConfig.tenant``. Each ``TenantMount`` describes an additional
    mount, at its own ``base_path``, for another tenant.
    """

    tenant: str
    base_path: str
    audience: str | list[str] | None = None
    cookie_name: str | None = None
    csrf_cookie_name: str | None = None
    default_user_role: str | None = None
    allow_user_registration: bool = False
    allow_user_registration_in_production: bool = False

    def effective_audience(self) -> str | list[str]:
        return self.audience if self.audience is not None else f"fast-domain:{self.tenant}"

    def effective_cookie_name(self) -> str:
        return self.cookie_name if self.cookie_name is not None else f"{self.tenant}_access_token"

    def effective_csrf_cookie_name(self) -> str:
        return (
            self.csrf_cookie_name
            if self.csrf_cookie_name is not None
            else f"{self.tenant}_csrf_token"
        )

    def effective_default_user_role(self, auth: "AuthConfig") -> str:
        return (
            self.default_user_role
            if self.default_user_role is not None
            else auth.default_user_role
        )


@dataclass(frozen=True)
class ResolvedAuthMount:
    """Effective settings for one auth mount (the default tenant or a TenantMount)."""

    tenant: str
    base_path: str
    audience: str | list[str]
    cookie_name: str
    csrf_cookie_name: str
    allow_user_registration: bool
    allow_user_registration_in_production: bool
    default_user_role: str

    @property
    def login_endpoint(self) -> str:
        return f"{self.base_path}/login"

    @property
    def logout_endpoint(self) -> str:
        return f"{self.base_path}/logout"

    @property
    def me_endpoint(self) -> str:
        return f"{self.base_path}/me"

    @property
    def token_url(self) -> str:
        """BearerTransport用の相対パス（先頭の / を除く）"""
        return f"{self.base_path.lstrip('/')}/login"


@dataclass
class AuthConfig:
    """認証関連の設定を集約

    Attributes:
        enable: 認証機能を有効化
        secret_key: JWT署名キー（環境変数推奨）。RS* 構成でも
            パスワードリセット・メール検証トークンの HMAC シークレットとして必須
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
    google_enable: bool = field(default=False)
    google_allow_signup: bool = field(default=False)
    google_allow_signup_in_production: bool = field(default=False)
    google_signup_role: str | None = field(default=None)
    google_client_id: str | None = field(default=None)
    google_client_secret: str | None = field(default=None)
    google_token_endpoint: str = field(default="https://oauth2.googleapis.com/token")
    google_allowed_redirect_uris: list[str] = field(default_factory=list)
    google_allowed_domains: list[str] = field(default_factory=list)
    google_require_nonce: bool = field(default=False)
    google_jwks_url: str = field(default="https://www.googleapis.com/oauth2/v3/certs")
    google_jwks_cache_seconds: int = field(default=3600)
    google_signup_profiles: list[GoogleSignupProfile] = field(default_factory=list)

    # 初期管理者ユーザー設定（create-admin コマンド用）
    default_admin_email: str = field(default="admin@localhost")
    default_admin_password: str | None = field(default=None)
    default_admin_role: str = field(default="admin")

    # パスワードハッシュ化アルゴリズム

    # Login rate limit settings
    login_rate_limit_enabled: bool = field(default=True)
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

    # テナント設定
    tenant: str = field(default="default")
    tenant_mounts: list[TenantMount] = field(default_factory=list)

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

    def resolve_default_mount(self) -> ResolvedAuthMount:
        """Return the effective settings for the default tenant mount."""
        return ResolvedAuthMount(
            tenant=normalize_tenant(self.tenant),
            base_path=self.base_path,
            audience=self.access_token_audience,
            cookie_name=self.cookie_name,
            csrf_cookie_name=self.csrf_cookie_name,
            allow_user_registration=self.allow_user_registration,
            allow_user_registration_in_production=self.allow_user_registration_in_production,
            default_user_role=self.default_user_role,
        )

    def resolve_tenant_mount(self, mount: TenantMount) -> ResolvedAuthMount:
        """Return the effective settings for one configured ``TenantMount``."""
        return ResolvedAuthMount(
            tenant=normalize_tenant(mount.tenant),
            base_path=mount.base_path,
            audience=mount.effective_audience(),
            cookie_name=mount.effective_cookie_name(),
            csrf_cookie_name=mount.effective_csrf_cookie_name(),
            allow_user_registration=mount.allow_user_registration,
            allow_user_registration_in_production=mount.allow_user_registration_in_production,
            default_user_role=mount.effective_default_user_role(self),
        )

    def resolve_all_mounts(self) -> list[ResolvedAuthMount]:
        """Return the default mount followed by every configured tenant mount."""
        return [self.resolve_default_mount()] + [
            self.resolve_tenant_mount(mount) for mount in self.tenant_mounts
        ]

    def find_tenant_mount(self, tenant: str) -> TenantMount | None:
        """Return the configured ``TenantMount`` named ``tenant``, if any."""
        normalized = normalize_tenant(tenant)
        for mount in self.tenant_mounts:
            if normalize_tenant(mount.tenant) == normalized:
                return mount
        return None

    def resolve_mount_for_path(self, path: str) -> ResolvedAuthMount | None:
        """Return the mount whose base_path is a path-segment prefix of ``path``, if any."""
        best: ResolvedAuthMount | None = None
        for mount in self.resolve_all_mounts():
            if path == mount.base_path or path.startswith(f"{mount.base_path}/"):
                if best is None or len(mount.base_path) > len(best.base_path):
                    best = mount
        return best

    def resolve_mount(self, tenant: str | None = None) -> ResolvedAuthMount:
        """Return the effective mount settings for ``tenant`` (default: the default tenant)."""
        if tenant is None:
            return self.resolve_default_mount()
        normalized = normalize_tenant(tenant)
        if normalized == normalize_tenant(self.tenant):
            return self.resolve_default_mount()
        mount = self.find_tenant_mount(normalized)
        if mount is None:
            raise ValueError(f"Unknown auth tenant mount: {tenant!r}")
        return self.resolve_tenant_mount(mount)

    @staticmethod
    def is_production_env(exec_env: str | None) -> bool:
        return (exec_env or "").strip().lower() in PRODUCTION_EXEC_ENVS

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

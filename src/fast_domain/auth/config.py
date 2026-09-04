"""認証機能の設定"""

from dataclasses import dataclass, field
from urllib.parse import urlparse

from fast_domain.auth.normalization import normalize_role, normalize_tenant

DEFAULT_AUTH_SECRET_KEY = "CHANGE_THIS_SECRET_KEY"
DEFAULT_ADMIN_PASSWORD = "admin123"
PRODUCTION_EXEC_ENVS = {"prod", "production"}


class AuthProductionConfigError(RuntimeError):
    """Raised when auth settings are unsafe for production."""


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


def _audience_set(audience: str | list[str]) -> frozenset[str]:
    return frozenset([audience] if isinstance(audience, str) else audience)


def _base_path_overlaps(a: str, b: str) -> bool:
    """Return True when ``a`` and ``b`` are equal or one is a path-segment prefix of the other."""
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if not longer.startswith(shorter):
        return False
    return len(longer) == len(shorter) or longer[len(shorter)] == "/"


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
        """Fail fast when production auth settings are unsafe."""
        google_errors: list[str] = []
        profile_paths: set[str] = set()
        legacy_google_path = f"{self.base_path}/google/id-token"
        known_tenant_names: set[str] = set()
        try:
            known_tenant_names.add(normalize_tenant(self.tenant or ""))
        except ValueError:
            pass
        for mount in self.tenant_mounts:
            try:
                known_tenant_names.add(normalize_tenant(mount.tenant))
            except ValueError:
                pass
        for profile in self.google_signup_profiles:
            normalized_sign_in_roles = (
                frozenset(normalize_role(role) for role in profile.sign_in_roles)
                if profile.sign_in_roles is not None
                else None
            )
            if not profile.path or not profile.path.startswith("/"):
                google_errors.append(
                    "config.auth.google_signup_profiles paths must be non-empty "
                    "absolute paths"
                )
            elif profile.path in profile_paths:
                google_errors.append(
                    "config.auth.google_signup_profiles paths must be unique: "
                    f"{profile.path}"
                )
            else:
                profile_paths.add(profile.path)
            if profile.tenant is not None:
                try:
                    profile_tenant_name = normalize_tenant(profile.tenant)
                except ValueError:
                    google_errors.append(
                        "config.auth.google_signup_profiles tenant must not be "
                        f"blank: {profile.path}"
                    )
                else:
                    if profile_tenant_name not in known_tenant_names:
                        google_errors.append(
                            "config.auth.google_signup_profiles tenant must be "
                            "the default tenant or a tenant_mounts entry: "
                            f"{profile.path} (tenant={profile.tenant!r})"
                        )
            if self.google_enable and profile.path == legacy_google_path:
                google_errors.append(
                    "Google signup profile path collides with the legacy Google route: "
                    f"{profile.path}"
                )
            if not self.enable:
                google_errors.append(
                    "config.auth.enable must be True when Google signup profiles "
                    "are configured"
                )
            effective_client_id = profile.effective_client_id(self)
            effective_client_secret = profile.effective_client_secret(self)
            effective_redirect_uris = profile.effective_allowed_redirect_uris(self)
            if not effective_client_id or not effective_client_id.strip():
                google_errors.append(
                    "Each Google signup profile requires a usable effective client_id"
                )
            if effective_client_secret and self.is_production_env(exec_env):
                if not effective_redirect_uris:
                    google_errors.append(
                        "Each Google code sign-in mount requires allowed_redirect_uris in production"
                    )
            if profile.allow_signup:
                from fast_domain.auth.manager import requires_admin_password_guard

                signup_role = profile.effective_signup_role(self)
                if requires_admin_password_guard(
                    signup_role,
                    self.default_admin_role,
                ):
                    google_errors.append(
                        "The effective Google signup profile role must not be "
                        "admin-equivalent"
                    )
                if (
                    normalized_sign_in_roles is not None
                    and normalize_role(signup_role) not in normalized_sign_in_roles
                ):
                    google_errors.append(
                        "The effective Google signup profile role must be included "
                        "in sign_in_roles"
                    )
        if self.google_allow_signup and not self.google_enable:
            google_errors.append(
                "config.auth.google_enable must be True when "
                "config.auth.google_allow_signup=True"
            )
        if self.google_allow_signup:
            from fast_domain.auth.manager import requires_admin_password_guard

            signup_role = (
                self.google_signup_role
                if self.google_signup_role is not None
                else self.default_user_role
            )
            if requires_admin_password_guard(signup_role, self.default_admin_role):
                google_errors.append(
                    "The effective Google signup role must not be admin-equivalent"
                )
        has_code_mount_secret = bool(self.google_client_secret) or any(
            profile.effective_client_secret(self)
            for profile in self.google_signup_profiles
        )
        if self.google_enable:
            if not self.enable:
                google_errors.append(
                    "config.auth.enable must be True when config.auth.google_enable=True"
                )
            if not self.google_client_id or not self.google_client_id.strip():
                google_errors.append(
                    "config.auth.google_client_id must be set when "
                    "config.auth.google_enable=True"
                )
            if urlparse(self.google_jwks_url).scheme.lower() != "https":
                google_errors.append("config.auth.google_jwks_url must use https")
            if self.google_client_secret and self.is_production_env(exec_env):
                if not self.google_allowed_redirect_uris:
                    google_errors.append(
                        "config.auth.google_allowed_redirect_uris must be set for Google code sign-in in production"
                    )
            if has_code_mount_secret and self.is_production_env(exec_env):
                if urlparse(self.google_token_endpoint).scheme.lower() != "https":
                    google_errors.append("config.auth.google_token_endpoint must use https")
        elif self.google_signup_profiles:
            if urlparse(self.google_jwks_url).scheme.lower() != "https":
                google_errors.append("config.auth.google_jwks_url must use https")
            if has_code_mount_secret and (
                self.is_production_env(exec_env)
                and urlparse(self.google_token_endpoint).scheme.lower() != "https"
            ):
                google_errors.append("config.auth.google_token_endpoint must use https")

        if not self.enable:
            if google_errors:
                raise AuthProductionConfigError("; ".join(google_errors))
            return

        errors = google_errors

        mount_descriptors: list[tuple[str, str, str, frozenset[str], str, str]] = []
        try:
            default_tenant_name = normalize_tenant(self.tenant or "")
        except ValueError:
            default_tenant_name = None
            errors.append("config.auth.tenant must not be blank")
        if default_tenant_name is not None:
            mount_descriptors.append(
                (
                    "the default mount",
                    default_tenant_name,
                    self.base_path,
                    _audience_set(self.access_token_audience),
                    self.cookie_name,
                    self.csrf_cookie_name,
                )
            )
        for mount in self.tenant_mounts:
            label = f"tenant_mounts[tenant={mount.tenant!r}]"
            try:
                mount_tenant_name = normalize_tenant(mount.tenant)
            except ValueError:
                errors.append(f"{label} tenant must not be blank")
                continue
            mount_descriptors.append(
                (
                    label,
                    mount_tenant_name,
                    mount.base_path,
                    _audience_set(mount.effective_audience()),
                    mount.effective_cookie_name(),
                    mount.effective_csrf_cookie_name(),
                )
            )

        seen_tenant_names: dict[str, str] = {}
        seen_base_paths: list[tuple[str, str]] = []
        seen_audiences: list[tuple[str, frozenset[str]]] = []
        seen_cookie_names: dict[str, str] = {}
        seen_csrf_cookie_names: dict[str, str] = {}
        for label, tenant_name, base_path, audience_set, cookie_name, csrf_cookie_name in mount_descriptors:
            if tenant_name in seen_tenant_names:
                errors.append(
                    "config.auth tenant names must be unique across the default "
                    f"mount and tenant_mounts: {tenant_name!r} is used by both "
                    f"{seen_tenant_names[tenant_name]} and {label}"
                )
            else:
                seen_tenant_names[tenant_name] = label

            if not base_path:
                errors.append(f"{label} base_path must not be blank")
            else:
                for other_label, other_base_path in seen_base_paths:
                    if _base_path_overlaps(base_path, other_base_path):
                        errors.append(
                            "config.auth base_path values must be unique and none "
                            f"a prefix of another: {label} ({base_path!r}) overlaps "
                            f"{other_label} ({other_base_path!r})"
                        )
                seen_base_paths.append((label, base_path))

            for other_label, other_audience_set in seen_audiences:
                shared = audience_set & other_audience_set
                if shared:
                    errors.append(
                        "config.auth effective audiences must be pairwise disjoint: "
                        f"{label} and {other_label} share {sorted(shared)}"
                    )
            seen_audiences.append((label, audience_set))

            if cookie_name in seen_cookie_names:
                errors.append(
                    "config.auth effective cookie_name values must be unique: "
                    f"{cookie_name!r} is used by both {seen_cookie_names[cookie_name]} "
                    f"and {label}"
                )
            else:
                seen_cookie_names[cookie_name] = label

            if csrf_cookie_name in seen_csrf_cookie_names:
                errors.append(
                    "config.auth effective csrf_cookie_name values must be unique: "
                    f"{csrf_cookie_name!r} is used by both "
                    f"{seen_csrf_cookie_names[csrf_cookie_name]} and {label}"
                )
            else:
                seen_csrf_cookie_names[csrf_cookie_name] = label

        if self.csrf_token_ttl_seconds <= 0:
            errors.append("config.auth.csrf_token_ttl_seconds must be greater than zero")

        if not self.enable_bearer and not self.enable_cookie:
            errors.append(
                "At least one authentication transport must be enabled: "
                "config.auth.enable_bearer or config.auth.enable_cookie"
            )

        asymmetric_algorithm = self.algorithm.upper().startswith("RS")
        if asymmetric_algorithm:
            if not self.private_key:
                errors.append("config.auth.private_key must be set for RS* JWT algorithms")
            if not self.public_key:
                errors.append("config.auth.public_key must be set for RS* JWT algorithms")
            if not self.secret_key or self.secret_key == DEFAULT_AUTH_SECRET_KEY:
                errors.append(
                    "RS* JWT signing uses config.auth.private_key/public_key, but "
                    "config.auth.secret_key is still required as the HMAC secret "
                    "for password-reset and verification tokens; set it to a "
                    "project-specific value (not CHANGE_THIS_SECRET_KEY)"
                )
        elif not self.secret_key or self.secret_key == DEFAULT_AUTH_SECRET_KEY:
            errors.append(
                "config.auth.secret_key must be set and must not use "
                "CHANGE_THIS_SECRET_KEY"
            )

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

        if self.enable_cookie and not self.cookie_secure:
            errors.append("config.auth.cookie_secure must be True in production")

        if self.allow_user_registration and not self.allow_user_registration_in_production:
            errors.append(
                "config.auth.allow_user_registration=True requires "
                "config.auth.allow_user_registration_in_production=True in production"
            )

        if self.google_allow_signup and not self.google_allow_signup_in_production:
            errors.append(
                "config.auth.google_allow_signup=True requires "
                "config.auth.google_allow_signup_in_production=True in production"
            )
        for profile in self.google_signup_profiles:
            if profile.allow_signup and not profile.allow_signup_in_production:
                errors.append(
                    "Google signup profile "
                    f"{profile.path} requires allow_signup_in_production=True "
                    "in production"
                )
        for mount in self.tenant_mounts:
            if mount.allow_user_registration and not mount.allow_user_registration_in_production:
                errors.append(
                    f"tenant_mounts entry {mount.tenant!r} requires "
                    "allow_user_registration_in_production=True in production"
                )

        if errors:
            raise AuthProductionConfigError("; ".join(errors))

    def get_runtime_secret_key(self, *, exec_env: str | None) -> str:
        self.validate_production_safety(exec_env=exec_env)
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

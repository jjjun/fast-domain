"""Authentication backend configuration."""

from __future__ import annotations

import functools
import inspect
import logging
from dataclasses import dataclass
from typing import Any, Callable

from fastapi import Response
from fastapi_users import FastAPIUsers
from fastapi_users.authentication import (
    AuthenticationBackend,
    BearerTransport,
    CookieTransport,
    JWTStrategy,
)

from fast_domain.auth._config import load_auth_runtime
from fast_domain.auth.config import AuthConfig, ResolvedAuthMount
from fast_domain.auth.csrf import CSRF_HEADER_NAME, issue_csrf_token
from fast_domain.auth.jwt import (
    FastDomainJWTStrategy,
    get_token_expiration_metadata,
    is_asymmetric_jwt_algorithm,
)
from fast_domain.auth.manager import get_user_manager_for
from fast_domain.auth.models import User
from fast_domain.auth.mounts import _longest_prefix_mount
from fast_domain.auth.normalization import normalize_tenant
from fast_domain.auth.schemas import TokenResponse

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AuthMount:
    """Runtime bindings for one auth mount, rebuilt by ``configure_auth()``."""

    settings: ResolvedAuthMount
    get_user_manager: Callable
    current_user: Callable
    current_active_user: Callable
    current_user_optional: Callable

    @property
    def tenant(self) -> str:
        return self.settings.tenant

    @property
    def base_path(self) -> str:
        return self.settings.base_path

    @property
    def cookie_name(self) -> str:
        return self.settings.cookie_name

    @property
    def csrf_cookie_name(self) -> str:
        return self.settings.csrf_cookie_name

    @property
    def login_device_cookie_name(self) -> str:
        return self.settings.login_device_cookie_name

    @property
    def allow_user_registration(self) -> bool:
        return self.settings.allow_user_registration

    @property
    def allow_self_deletion(self) -> bool:
        return self.settings.allow_self_deletion

    @property
    def allow_password_login(self) -> bool:
        return self.settings.allow_password_login

    @property
    def default_user_role(self) -> str:
        return self.settings.default_user_role

    @property
    def login_endpoint(self) -> str:
        return self.settings.login_endpoint

    @property
    def logout_endpoint(self) -> str:
        return self.settings.logout_endpoint

    @property
    def logout_all_endpoint(self) -> str:
        return self.settings.logout_all_endpoint

    @property
    def token_url(self) -> str:
        return self.settings.token_url


_auth_backends: list[AuthenticationBackend] = []
_fastapi_users: FastAPIUsers[User, int] | None = None
_current_user_dependency: Callable | None = None
_current_active_user_dependency: Callable | None = None
_current_optional_user_dependency: Callable | None = None
_jwt_strategy_cache: dict[tuple[Any, ...], JWTStrategy] = {}
_dependency_parameter_cache: dict[int, tuple[Callable, frozenset[str]]] = {}
_mount_registry: dict[str, AuthMount] = {}
_default_tenant_name: str | None = None
_stable_tenant_active_user: dict[str, Callable] = {}
_stable_tenant_optional_user: dict[str, Callable] = {}


def _sync_dependency_signature(target: Callable, dependency: Callable | None) -> None:
    """Synchronize a stable dependency function with a FastAPI Users dependency."""
    if dependency is not None:
        target.__signature__ = inspect.signature(dependency)
        _get_dependency_parameter_names(dependency)


def _get_dependency_parameter_names(dependency: Callable) -> frozenset[str]:
    """Return accepted dependency parameter names without repeated signature work."""
    cache_key = id(dependency)
    cached = _dependency_parameter_cache.get(cache_key)
    if cached is not None and cached[0] is dependency:
        return cached[1]

    parameter_names = frozenset(inspect.signature(dependency).parameters)
    _dependency_parameter_cache[cache_key] = (dependency, parameter_names)
    return parameter_names


async def _call_dependency(dependency: Callable | None, *args, **kwargs):
    """Call a configured dependency while tolerating stale extra keyword values."""
    if dependency is None:
        raise RuntimeError("Authentication dependency is not configured")

    parameter_names = _get_dependency_parameter_names(dependency)
    accepted_kwargs = {
        name: value
        for name, value in kwargs.items()
        if name in parameter_names
    }
    result = dependency(*args, **accepted_kwargs)
    if inspect.isawaitable(result):
        return await result
    return result


async def current_user(*args: Any, **kwargs: Any):
    """FastAPI dependency returning the current authenticated user."""
    return await _call_dependency(get_current_user_dependency(), *args, **kwargs)


async def current_active_user(*args: Any, **kwargs: Any):
    """FastAPI dependency returning the current active authenticated user."""
    return await _call_dependency(get_current_active_user_dependency(), *args, **kwargs)


async def current_user_optional(*args: Any, **kwargs: Any):
    """FastAPI dependency returning the current active user or None."""
    return await _call_dependency(get_current_optional_user_dependency(), *args, **kwargs)


def get_jwt_strategy(tenant: str | None = None) -> JWTStrategy:
    """Return the current JWT strategy for a tenant mount (default: the default tenant)."""
    runtime = load_auth_runtime()
    auth_config = runtime.auth
    mount = auth_config.resolve_mount(tenant)

    algorithm = auth_config.algorithm
    lifetime_seconds = auth_config.access_token_expire_minutes * 60
    token_audience = mount.audience
    issuer = auth_config.access_token_issuer
    include_iat = auth_config.access_token_include_iat
    include_role = auth_config.access_token_include_role
    key_id = auth_config.key_id
    asymmetric = is_asymmetric_jwt_algorithm(algorithm)
    secret = auth_config.private_key if asymmetric else auth_config.secret_key
    public_key = auth_config.public_key if asymmetric else None

    audience_key = (
        ("str", token_audience)
        if isinstance(token_audience, str)
        else ("list", tuple(token_audience))
    )
    cache_key = (
        mount.tenant,
        secret,
        public_key,
        algorithm,
        key_id,
        issuer,
        audience_key,
        lifetime_seconds,
        include_iat,
        include_role,
    )
    cached = _jwt_strategy_cache.get(cache_key)
    if cached is not None:
        return cached

    if asymmetric:
        if not secret or not public_key:
            raise RuntimeError(
                "config.auth.private_key and config.auth.public_key must be set "
                "for RS* JWT algorithms; configure_auth() should already have "
                "raised AuthProductionConfigError if they were missing"
            )
    else:
        secret = auth_config.get_runtime_secret_key(exec_env=runtime.exec_env)

    strategy = FastDomainJWTStrategy(
        secret=secret,
        lifetime_seconds=lifetime_seconds,
        token_audience=token_audience,
        algorithm=algorithm,
        public_key=public_key,
        issuer=issuer,
        include_iat=include_iat,
        include_role=include_role,
        key_id=key_id,
    )
    _jwt_strategy_cache[cache_key] = strategy
    return strategy


def apply_login_cookie(response: Response, token: str, mount: AuthMount) -> None:
    """Set the auth cookie on a login response when cookie auth is enabled."""
    runtime = load_auth_runtime()
    auth_config = runtime.auth
    if not auth_config.enable_cookie:
        return

    response.set_cookie(
        key=mount.cookie_name,
        value=token,
        max_age=auth_config.access_token_expire_minutes * 60,
        httponly=auth_config.cookie_httponly,
        secure=auth_config.cookie_secure,
        samesite=auth_config.cookie_samesite,
    )


def apply_login_device_cookie(response: Response, token: str, mount: AuthMount) -> None:
    """Set the password-login device cookie for one auth mount."""
    auth_config = load_auth_runtime().auth
    if not auth_config.login_device_cookie_enabled:
        return

    response.set_cookie(
        key=mount.login_device_cookie_name,
        value=token,
        max_age=auth_config.login_device_cookie_max_age_seconds,
        httponly=True,
        secure=auth_config.cookie_secure,
        samesite=auth_config.cookie_samesite,
        path=mount.login_endpoint,
    )


def clear_auth_cookie(response: Response, mount: AuthMount) -> None:
    """Clear the auth cookie on a logout response when cookie auth is enabled."""
    runtime = load_auth_runtime()
    auth_config = runtime.auth
    if not auth_config.enable_cookie:
        return

    response.delete_cookie(
        key=mount.cookie_name,
        httponly=auth_config.cookie_httponly,
        secure=auth_config.cookie_secure,
        samesite=auth_config.cookie_samesite,
    )


def apply_csrf_cookie(response: Response, csrf_token: str, mount: AuthMount) -> None:
    """Set the CSRF cookie for a signed CSRF token value."""
    auth_config = load_auth_runtime().auth
    response.set_cookie(
        key=mount.csrf_cookie_name,
        value=csrf_token,
        max_age=auth_config.csrf_token_ttl_seconds,
        httponly=False,
        secure=auth_config.cookie_secure,
        samesite=auth_config.cookie_samesite,
    )


def clear_csrf_cookie(response: Response, mount: AuthMount) -> None:
    """Clear the CSRF cookie."""
    auth_config = load_auth_runtime().auth
    response.delete_cookie(
        key=mount.csrf_cookie_name,
        httponly=False,
        secure=auth_config.cookie_secure,
        samesite=auth_config.cookie_samesite,
    )


def clear_login_device_cookie(response: Response, mount: AuthMount) -> None:
    """Clear the password-login device cookie for one auth mount."""
    auth_config = load_auth_runtime().auth
    response.delete_cookie(
        key=mount.login_device_cookie_name,
        httponly=True,
        secure=auth_config.cookie_secure,
        samesite=auth_config.cookie_samesite,
        path=mount.login_endpoint,
    )


async def _issue_login_session(
    response: Response,
    user: User,
    mount: AuthMount,
    auth_config: AuthConfig,
) -> TokenResponse:
    """Issue the access token of a signed-in user and set its cookies.

    Password login and Google sign-in both end here, so the two entry points
    return the same body and set the same cookies. The token is written with
    the JWT strategy of ``mount``. With cookie authentication enabled, the
    response gets the auth cookie, then the ``X-CSRF-Token`` header, then the
    CSRF cookie; the CSRF token is bound to the access token issued here.
    Without it, the response gets no cookie and no CSRF token.
    """
    strategy = get_jwt_strategy(mount.tenant)
    if isinstance(strategy, FastDomainJWTStrategy):
        token, expiration_metadata = await strategy.write_token_with_metadata(user)
    else:
        token = await strategy.write_token(user)
        expiration_metadata = get_token_expiration_metadata(token)
    apply_login_cookie(response, token, mount)
    csrf_token = issue_csrf_token(token) if auth_config.enable_cookie else None
    if csrf_token:
        response.headers[CSRF_HEADER_NAME] = csrf_token
        apply_csrf_cookie(response, csrf_token, mount)

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        csrf_token=csrf_token,
        **expiration_metadata,
    )


def _build_mount_backends(
    auth_config: AuthConfig,
    resolved: ResolvedAuthMount,
) -> list[AuthenticationBackend]:
    """Build authentication backends bound to one resolved auth mount."""
    backends: list[AuthenticationBackend] = []
    # fastapi_users wraps get_strategy in Depends(...), so it must not expose an
    # introspectable "tenant" parameter (FastAPI would treat it as an injectable
    # query/path param and override the bound value from the request).
    # functools.partial hides the bound positional argument from inspect.signature.
    bound_get_jwt_strategy = functools.partial(get_jwt_strategy, resolved.tenant)

    if auth_config.enable_bearer:
        backends.append(
            AuthenticationBackend(
                name="jwt-bearer",
                transport=BearerTransport(tokenUrl=resolved.token_url),
                get_strategy=bound_get_jwt_strategy,
            )
        )

    if auth_config.enable_cookie:
        backends.append(
            AuthenticationBackend(
                name="jwt-cookie",
                transport=CookieTransport(
                    cookie_name=resolved.cookie_name,
                    cookie_max_age=auth_config.access_token_expire_minutes * 60,
                    cookie_secure=auth_config.cookie_secure,
                    cookie_httponly=auth_config.cookie_httponly,
                    cookie_samesite=auth_config.cookie_samesite,
                ),
                get_strategy=bound_get_jwt_strategy,
            )
        )

    return backends


def configure_auth() -> FastAPIUsers[User, int]:
    """Rebuild auth backends and dependency callables from current config."""
    global _auth_backends
    global _fastapi_users
    global _current_user_dependency
    global _current_active_user_dependency
    global _current_optional_user_dependency
    global _jwt_strategy_cache
    global _mount_registry
    global _default_tenant_name

    runtime = load_auth_runtime()
    auth_config = runtime.auth
    auth_config.validate_production_safety(exec_env=runtime.exec_env)
    if (
        (auth_config.login_rate_limit_enabled or auth_config.registration_rate_limit_enabled)
        and auth_config.rate_limit_store.strip().lower() == "memory"
        and auth_config.is_production_env(runtime.exec_env)
    ):
        logger.warning(
            "config.auth.rate_limit_store='memory' is process-local; "
            "use 'redis' for production rate limiting."
        )
    if (
        any(mount.allow_user_registration for mount in auth_config.resolve_all_mounts())
        and not auth_config.registration_rate_limit_enabled
        and auth_config.is_production_env(runtime.exec_env)
    ):
        logger.warning(
            "config.auth.registration_rate_limit_enabled=False while public registration "
            "is enabled; configure a registration rate limit for production."
        )

    _jwt_strategy_cache = {}
    mount_registry: dict[str, AuthMount] = {}
    mount_backends: dict[str, list[AuthenticationBackend]] = {}
    mount_fastapi_users: dict[str, FastAPIUsers[User, int]] = {}
    for resolved in auth_config.resolve_all_mounts():
        backends = _build_mount_backends(auth_config, resolved)
        fastapi_users = FastAPIUsers[User, int](get_user_manager_for(resolved.tenant), backends)
        mount_backends[resolved.tenant] = backends
        mount_fastapi_users[resolved.tenant] = fastapi_users
        mount_registry[resolved.tenant] = AuthMount(
            settings=resolved,
            get_user_manager=get_user_manager_for(resolved.tenant),
            current_user=fastapi_users.current_user(),
            current_active_user=fastapi_users.current_user(active=True),
            current_user_optional=fastapi_users.current_user(optional=True, active=True),
        )

    _mount_registry = mount_registry
    _default_tenant_name = normalize_tenant(auth_config.tenant)
    default_mount = mount_registry[_default_tenant_name]

    _auth_backends = mount_backends[_default_tenant_name]
    _fastapi_users = mount_fastapi_users[_default_tenant_name]
    _current_user_dependency = default_mount.current_user
    _current_active_user_dependency = default_mount.current_active_user
    _current_optional_user_dependency = default_mount.current_user_optional

    _sync_dependency_signature(current_user, _current_user_dependency)
    _sync_dependency_signature(current_active_user, _current_active_user_dependency)
    _sync_dependency_signature(current_user_optional, _current_optional_user_dependency)

    for tenant, dependency in _stable_tenant_active_user.items():
        mount = mount_registry.get(tenant)
        if mount is not None:
            _sync_dependency_signature(dependency, mount.current_active_user)
    for tenant, dependency in _stable_tenant_optional_user.items():
        mount = mount_registry.get(tenant)
        if mount is not None:
            _sync_dependency_signature(dependency, mount.current_user_optional)

    return _fastapi_users


def get_auth_mount(tenant: str | None = None) -> AuthMount:
    """Return the runtime bindings for a configured auth mount.

    ``tenant=None`` returns the default tenant mount.
    """
    if not _mount_registry:
        configure_auth()
    if tenant is None:
        return _mount_registry[_default_tenant_name]
    normalized = normalize_tenant(tenant)
    mount = _mount_registry.get(normalized)
    if mount is None:
        raise RuntimeError(f"Unknown auth tenant mount: {tenant!r}")
    return mount


def iter_auth_mounts() -> list[AuthMount]:
    """Return the configured auth mounts in resolution order (default mount first)."""
    if not _mount_registry:
        configure_auth()
    return list(_mount_registry.values())


def find_auth_mount_for_path(path: str) -> AuthMount | None:
    """Return the registered mount whose base_path is a path-segment prefix of ``path``, if any."""
    return _longest_prefix_mount(iter_auth_mounts(), path)


def get_current_active_user_for(tenant: str) -> Callable:
    """Return a stable dependency requiring an active user on ``tenant``'s mount.

    The returned callable stays valid across a later ``configure_auth()``
    rebuild, mirroring the default-tenant ``current_active_user`` dependency.
    """
    normalized = normalize_tenant(tenant)
    cached = _stable_tenant_active_user.get(normalized)
    if cached is not None:
        return cached

    async def _current_active_user_for_tenant(*args: Any, **kwargs: Any):
        return await _call_dependency(get_auth_mount(normalized).current_active_user, *args, **kwargs)

    _stable_tenant_active_user[normalized] = _current_active_user_for_tenant
    existing_mount = _mount_registry.get(normalized)
    if existing_mount is not None:
        _sync_dependency_signature(_current_active_user_for_tenant, existing_mount.current_active_user)
    return _current_active_user_for_tenant


def get_current_optional_user_for(tenant: str) -> Callable:
    """Return a stable dependency resolving ``tenant``'s current active user, or None.

    The returned callable stays valid across a later ``configure_auth()``
    rebuild, mirroring the default-tenant ``current_user_optional`` dependency.
    """
    normalized = normalize_tenant(tenant)
    cached = _stable_tenant_optional_user.get(normalized)
    if cached is not None:
        return cached

    async def _current_optional_user_for_tenant(*args: Any, **kwargs: Any):
        return await _call_dependency(get_auth_mount(normalized).current_user_optional, *args, **kwargs)

    _stable_tenant_optional_user[normalized] = _current_optional_user_for_tenant
    existing_mount = _mount_registry.get(normalized)
    if existing_mount is not None:
        _sync_dependency_signature(_current_optional_user_for_tenant, existing_mount.current_user_optional)
    return _current_optional_user_for_tenant


def get_current_user_dependency() -> Callable:
    return _current_user_dependency or configure_auth().current_user()


def get_current_active_user_dependency() -> Callable:
    return _current_active_user_dependency or configure_auth().current_user(active=True)


def get_current_optional_user_dependency() -> Callable:
    return _current_optional_user_dependency or configure_auth().current_user(optional=True, active=True)

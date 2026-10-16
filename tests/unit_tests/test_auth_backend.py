"""Unit tests for auth backend runtime helpers."""

import inspect

import pytest

from fast_domain.auth import backend
from fast_domain.auth.backend import get_jwt_strategy
from fast_domain.auth.config import TenantMount


def _clear_jwt_strategy_cache() -> None:
    backend._jwt_strategy_cache = {}


def test_get_jwt_strategy_reuses_instance_for_same_config(test_config):
    _clear_jwt_strategy_cache()
    test_config.auth.secret_key = "jwt-cache-test-secret-with-at-least-32-bytes"
    test_config.auth.algorithm = "HS256"
    test_config.auth.access_token_issuer = "cache-test"

    first = get_jwt_strategy()
    second = get_jwt_strategy()

    assert second is first


def test_get_jwt_strategy_rebuilds_when_config_changes(test_config):
    _clear_jwt_strategy_cache()
    test_config.auth.secret_key = "jwt-cache-test-secret-with-at-least-32-bytes"
    test_config.auth.algorithm = "HS256"

    first = get_jwt_strategy()
    test_config.auth.access_token_issuer = "changed-issuer"
    second = get_jwt_strategy()

    assert second is not first


def test_configure_auth_syncs_stable_dependency_signatures(test_config):
    test_config.auth.secret_key = "dependency-signature-test-secret"

    backend.configure_auth()

    assert "DynamicDependency" not in vars(backend)
    assert inspect.signature(backend.current_user) == inspect.signature(
        backend.get_current_user_dependency()
    )
    assert inspect.signature(backend.current_active_user) == inspect.signature(
        backend.get_current_active_user_dependency()
    )
    assert inspect.signature(backend.current_user_optional) == inspect.signature(
        backend.get_current_optional_user_dependency()
    )


async def test_current_user_dependency_caches_signature_parameters(monkeypatch):
    async def dependency(jwtbearer: str):
        return jwtbearer

    calls = []
    real_signature = inspect.signature

    def fake_signature(target):
        calls.append(target)
        return real_signature(target)

    monkeypatch.setattr(backend, "_current_user_dependency", dependency)
    monkeypatch.setattr(backend, "_dependency_parameter_cache", {})
    monkeypatch.setattr(backend.inspect, "signature", fake_signature)

    assert await backend.current_user(jwtbearer="one", jwtcookie="stale") == "one"
    assert await backend.current_user(jwtbearer="two", jwtcookie="stale") == "two"

    assert calls == [dependency]


async def test_current_user_dependency_filters_stale_keyword_arguments(monkeypatch):
    async def dependency(jwtbearer: str):
        return jwtbearer

    monkeypatch.setattr(backend, "_current_user_dependency", dependency)

    result = await backend.current_user(jwtbearer="token", jwtcookie="stale")

    assert result == "token"


async def test_get_jwt_strategy_does_not_revalidate_for_cached_rs256_strategy(
    test_config, monkeypatch, async_db_test, rsa_key_pair
):
    from fastapi import Request
    from repom.database import get_async_db_session

    from fast_domain.auth.config import AuthConfig
    from fast_domain.auth.manager import UserManager, get_user_manager_for
    from fast_domain.auth.streaming import resolve_stream_auth_user_optional
    from tests.factories import UserFactory

    _clear_jwt_strategy_cache()
    test_config.auth.algorithm = "RS256"
    test_config.auth.private_key, test_config.auth.public_key = rsa_key_pair
    test_config.auth.secret_key = "jwt-cache-test-secret-with-at-least-32-bytes"

    calls = []
    original_validate = AuthConfig.validate_production_safety

    def _counting_validate(self, *, exec_env):
        calls.append(exec_env)
        return original_validate(self, exec_env=exec_env)

    monkeypatch.setattr(AuthConfig, "validate_production_safety", _counting_validate)

    first = get_jwt_strategy()
    second = get_jwt_strategy()
    third = get_jwt_strategy()

    assert calls == []
    assert first is second
    assert second is third

    # get_runtime_secret_key() is reachable per-request from get_user_manager_for()
    # and resolve_stream_auth_user_optional() (not just from get_jwt_strategy()); neither
    # must revalidate either (#369 review).
    user_manager = await get_user_manager_for("default")(session=async_db_test)
    assert isinstance(user_manager, UserManager)
    assert calls == []

    user = UserFactory.with_password(
        "testpass123", email="rs256-stream-user@example.com", role="user"
    )
    async_db_test.add(user)
    await async_db_test.commit()
    await async_db_test.refresh(user)

    token = await get_jwt_strategy().write_token(user)

    async def override_get_async_db_session():
        yield async_db_test

    class _AppStub:
        dependency_overrides = {get_async_db_session: override_get_async_db_session}

    request = Request(
        {
            "type": "http",
            "headers": [(b"authorization", f"Bearer {token}".encode())],
            "app": _AppStub(),
        }
    )

    resolved_user = await resolve_stream_auth_user_optional(request)

    assert resolved_user is not None
    assert resolved_user.email == "rs256-stream-user@example.com"
    assert calls == []


def test_get_jwt_strategy_caches_per_tenant(test_config):
    _clear_jwt_strategy_cache()
    test_config.auth.secret_key = "jwt-cache-test-secret-with-at-least-32-bytes"
    test_config.auth.algorithm = "HS256"
    test_config.auth.tenant_mounts = [TenantMount(tenant="a", base_path="/a/auth")]

    default_strategy = get_jwt_strategy()
    tenant_a_strategy = get_jwt_strategy("a")

    assert default_strategy is not tenant_a_strategy
    assert get_jwt_strategy() is default_strategy
    assert get_jwt_strategy("a") is tenant_a_strategy
    assert default_strategy.token_audience != tenant_a_strategy.token_audience


def test_configure_auth_builds_mount_registry_for_tenant_mounts(test_config):
    test_config.auth.secret_key = "mount-registry-test-secret-with-at-least-32-bytes"
    test_config.auth.tenant_mounts = [TenantMount(tenant="a", base_path="/a/auth")]

    backend.configure_auth()

    default_mount = backend.get_auth_mount()
    tenant_mount = backend.get_auth_mount("a")

    assert default_mount.tenant == "default"
    assert default_mount.base_path == "/auth"
    assert tenant_mount.tenant == "a"
    assert tenant_mount.base_path == "/a/auth"
    assert tenant_mount.cookie_name == "a_access_token"
    assert tenant_mount.csrf_cookie_name == "a_csrf_token"
    assert tenant_mount.login_endpoint == "/a/auth/login"
    assert tenant_mount.logout_endpoint == "/a/auth/logout"
    assert tenant_mount.logout_all_endpoint == "/a/auth/logout-all"
    assert tenant_mount.token_url == "a/auth/login"


def test_get_auth_mount_rejects_unknown_tenant(test_config):
    test_config.auth.secret_key = "mount-registry-test-secret-with-at-least-32-bytes"
    backend.configure_auth()

    with pytest.raises(RuntimeError, match="Unknown auth tenant mount"):
        backend.get_auth_mount("does-not-exist")


def test_get_current_active_user_for_returns_stable_dependency(test_config):
    test_config.auth.secret_key = "stable-dependency-test-secret-with-at-least-32-bytes"
    test_config.auth.tenant_mounts = [TenantMount(tenant="a", base_path="/a/auth")]
    backend.configure_auth()

    first = backend.get_current_active_user_for("a")
    second = backend.get_current_active_user_for("a")

    assert first is second
    assert backend.get_current_optional_user_for("a") is backend.get_current_optional_user_for("a")


def test_get_current_active_user_for_syncs_signature_on_first_use(
    test_config, monkeypatch
):
    monkeypatch.setattr(backend, "_auth_backends", [])
    monkeypatch.setattr(backend, "_fastapi_users", None)
    monkeypatch.setattr(backend, "_current_user_dependency", None)
    monkeypatch.setattr(backend, "_current_active_user_dependency", None)
    monkeypatch.setattr(backend, "_current_optional_user_dependency", None)
    monkeypatch.setattr(backend, "_jwt_strategy_cache", {})
    monkeypatch.setattr(backend, "_dependency_parameter_cache", {})
    monkeypatch.setattr(backend, "_mount_registry", {})
    monkeypatch.setattr(backend, "_default_tenant_name", None)
    monkeypatch.setattr(backend, "_stable_tenant_active_user", {})
    monkeypatch.setattr(backend, "_stable_tenant_optional_user", {})
    monkeypatch.setattr(
        backend.current_user,
        "__signature__",
        inspect.signature(backend.current_user),
        raising=False,
    )
    monkeypatch.setattr(
        backend.current_active_user,
        "__signature__",
        inspect.signature(backend.current_active_user),
        raising=False,
    )
    monkeypatch.setattr(
        backend.current_user_optional,
        "__signature__",
        inspect.signature(backend.current_user_optional),
        raising=False,
    )

    test_config.auth.secret_key = "first-use-dependency-signature-test-secret"
    test_config.auth.tenant_mounts = [TenantMount(tenant="a", base_path="/a/auth")]
    backend.configure_auth()

    assert "a" not in backend._stable_tenant_active_user
    mount = backend.get_auth_mount("a")
    dependency = backend.get_current_active_user_for("a")

    assert backend._stable_tenant_active_user["a"] is dependency
    assert inspect.signature(dependency) == inspect.signature(mount.current_active_user)


def test_get_current_active_user_for_signature_resyncs_after_reconfigure(test_config):
    test_config.auth.secret_key = "reconfigure-test-secret-with-at-least-32-bytes"
    test_config.auth.tenant_mounts = [TenantMount(tenant="a", base_path="/a/auth")]
    backend.configure_auth()

    dependency = backend.get_current_active_user_for("a")

    backend.configure_auth()

    assert inspect.signature(dependency) == inspect.signature(
        backend.get_auth_mount("a").current_active_user
    )


def test_configure_auth_warns_on_memory_rate_limit_store_in_production(
    test_config, monkeypatch, caplog
):
    test_config.auth.secret_key = "memory-rate-limit-warning-secret"
    test_config.auth.cookie_secure = True
    test_config.auth.login_rate_limit_enabled = True
    test_config.auth.rate_limit_store = "memory"
    monkeypatch.setattr(test_config, "exec_env", "production")

    with caplog.at_level("WARNING", logger="fast_domain.auth.backend"):
        backend.configure_auth()

    assert any(
        "config.auth.rate_limit_store='memory' is process-local" in record.message
        for record in caplog.records
    )


def test_configure_auth_does_not_warn_for_redis_rate_limit_store(
    test_config, monkeypatch, caplog
):
    test_config.auth.secret_key = "redis-rate-limit-no-warning-secret"
    test_config.auth.cookie_secure = True
    test_config.auth.login_rate_limit_enabled = True
    test_config.auth.rate_limit_store = "redis"
    test_config.auth.rate_limit_redis_url = "redis://localhost:6379/0"
    monkeypatch.setattr(test_config, "exec_env", "production")

    with caplog.at_level("WARNING", logger="fast_domain.auth.backend"):
        backend.configure_auth()

    assert not any(
        "rate_limit_store" in record.message for record in caplog.records
    )


def test_configure_auth_does_not_warn_for_memory_rate_limit_store_outside_production(
    test_config, monkeypatch, caplog
):
    test_config.auth.secret_key = "memory-rate-limit-dev-secret-with-at-least-32-bytes"
    test_config.auth.login_rate_limit_enabled = True
    test_config.auth.rate_limit_store = "memory"
    monkeypatch.setattr(test_config, "exec_env", "development")

    with caplog.at_level("WARNING", logger="fast_domain.auth.backend"):
        backend.configure_auth()

    assert not any(
        "rate_limit_store" in record.message for record in caplog.records
    )


def test_configure_auth_warns_when_production_registration_has_no_rate_limit(
    test_config, monkeypatch, caplog
):
    test_config.auth.secret_key = "registration-rate-limit-warning-secret"
    test_config.auth.cookie_secure = True
    test_config.auth.allow_user_registration = True
    test_config.auth.allow_user_registration_in_production = True
    test_config.auth.registration_rate_limit_enabled = False
    monkeypatch.setattr(test_config, "exec_env", "production")

    with caplog.at_level("WARNING", logger="fast_domain.auth.backend"):
        backend.configure_auth()

    assert any(
        "registration_rate_limit_enabled=False" in record.message
        for record in caplog.records
    )

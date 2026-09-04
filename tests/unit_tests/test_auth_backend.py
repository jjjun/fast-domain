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
    test_config.auth.secret_key = "jwt-cache-test-secret"
    test_config.auth.algorithm = "HS256"
    test_config.auth.access_token_issuer = "cache-test"

    first = get_jwt_strategy()
    second = get_jwt_strategy()

    assert second is first


def test_get_jwt_strategy_rebuilds_when_config_changes(test_config):
    _clear_jwt_strategy_cache()
    test_config.auth.secret_key = "jwt-cache-test-secret"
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


@pytest.mark.asyncio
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


@pytest.mark.asyncio
async def test_current_user_dependency_filters_stale_keyword_arguments(monkeypatch):
    async def dependency(jwtbearer: str):
        return jwtbearer

    monkeypatch.setattr(backend, "_current_user_dependency", dependency)

    result = await backend.current_user(jwtbearer="token", jwtcookie="stale")

    assert result == "token"


def test_get_jwt_strategy_caches_per_tenant(test_config):
    _clear_jwt_strategy_cache()
    test_config.auth.secret_key = "jwt-cache-test-secret"
    test_config.auth.algorithm = "HS256"
    test_config.auth.tenant_mounts = [TenantMount(tenant="a", base_path="/a/auth")]

    default_strategy = get_jwt_strategy()
    tenant_a_strategy = get_jwt_strategy("a")

    assert default_strategy is not tenant_a_strategy
    assert get_jwt_strategy() is default_strategy
    assert get_jwt_strategy("a") is tenant_a_strategy
    assert default_strategy.token_audience != tenant_a_strategy.token_audience


def test_configure_auth_builds_mount_registry_for_tenant_mounts(test_config):
    test_config.auth.secret_key = "mount-registry-test-secret"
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
    assert tenant_mount.token_url == "a/auth/login"


def test_get_auth_mount_rejects_unknown_tenant(test_config):
    test_config.auth.secret_key = "mount-registry-test-secret"
    backend.configure_auth()

    with pytest.raises(RuntimeError, match="Unknown auth tenant mount"):
        backend.get_auth_mount("does-not-exist")


def test_get_current_active_user_for_returns_stable_dependency(test_config):
    test_config.auth.secret_key = "stable-dependency-test-secret"
    test_config.auth.tenant_mounts = [TenantMount(tenant="a", base_path="/a/auth")]
    backend.configure_auth()

    first = backend.get_current_active_user_for("a")
    second = backend.get_current_active_user_for("a")

    assert first is second
    assert backend.get_current_optional_user_for("a") is backend.get_current_optional_user_for("a")


def test_get_current_active_user_for_signature_resyncs_after_reconfigure(test_config):
    test_config.auth.secret_key = "reconfigure-test-secret"
    test_config.auth.tenant_mounts = [TenantMount(tenant="a", base_path="/a/auth")]
    backend.configure_auth()

    dependency = backend.get_current_active_user_for("a")

    backend.configure_auth()

    assert inspect.signature(dependency) == inspect.signature(
        backend.get_auth_mount("a").current_active_user
    )

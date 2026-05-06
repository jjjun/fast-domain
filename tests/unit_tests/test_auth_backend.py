"""Unit tests for auth backend runtime helpers."""

import inspect

import pytest

from fast_domain.auth import backend
from fast_domain.auth.backend import get_jwt_strategy


def _clear_jwt_strategy_cache() -> None:
    backend._jwt_strategy_cache_key = None
    backend._jwt_strategy_cache = None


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

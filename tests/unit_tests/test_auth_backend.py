"""Unit tests for auth backend runtime helpers."""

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

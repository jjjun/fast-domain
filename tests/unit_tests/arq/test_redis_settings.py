import pytest
from repom.config import config as repom_config

from fast_domain.arq.redis_settings import build_redis_settings


@pytest.mark.parametrize(
    ("exec_env", "host", "allow_insecure_remote"),
    [
        pytest.param("production", "redis.example.test", True, id="production-opt-in"),
        pytest.param("production", "localhost", False, id="production-local"),
        pytest.param("dev", "redis.example.test", False, id="development-remote"),
    ],
)
def test_build_redis_settings_allows_permitted_redis_hosts(
    monkeypatch,
    exec_env,
    host,
    allow_insecure_remote,
):
    monkeypatch.setattr(repom_config, "exec_env", exec_env)
    monkeypatch.setattr(repom_config.redis, "host", host)
    monkeypatch.setattr(
        repom_config.redis,
        "allow_insecure_remote",
        allow_insecure_remote,
    )

    settings = build_redis_settings()

    assert settings.host == host
    assert settings.port == repom_config.redis.port
    assert settings.database == repom_config.redis.database


def test_build_redis_settings_rejects_remote_redis_in_production(monkeypatch):
    monkeypatch.setattr(repom_config, "exec_env", "production")
    monkeypatch.setattr(repom_config.redis, "host", "redis.example.test")
    monkeypatch.setattr(repom_config.redis, "allow_insecure_remote", False)

    with pytest.raises(ValueError, match="REDIS_ALLOW_INSECURE_REMOTE=true"):
        build_redis_settings()


def test_build_worker_settings_rejects_remote_redis_in_production(monkeypatch):
    from fast_domain.arq.worker_builder import build_worker_settings

    monkeypatch.setattr(repom_config, "exec_env", "prod")
    monkeypatch.setattr(repom_config.redis, "host", "redis.example.test")
    monkeypatch.setattr(repom_config.redis, "allow_insecure_remote", False)

    with pytest.raises(ValueError, match="REDIS_ALLOW_INSECURE_REMOTE=true"):
        build_worker_settings([], [])

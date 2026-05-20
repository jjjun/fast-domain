from __future__ import annotations

import importlib.util
from pathlib import Path


def test_hook_config_runtime_check_for_repom_uses_sqlite() -> None:
    from repom.config import RepomConfig

    from fast_domain.config_hook import hook_config_runtime_check

    config = hook_config_runtime_check(RepomConfig())

    assert config.db_type == "sqlite"
    assert config.pgadmin.container.enabled is False
    assert config.db_name == "fast_domain"


def test_hook_config_runtime_check_for_fast_domain_disables_arq_autostart() -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config_runtime_check

    config = hook_config_runtime_check(FastDomainConfig())

    assert config.assets.enable is True
    assert config.tasks.enable is False
    assert config.arq.enable is False
    assert config.db.postgres_docker_auto_start is False
    assert config.arq.redis_docker_auto_start is False
    assert config.arq.cron_enabled is False
    assert "fast_domain.assets" in config.model_locations


def test_fast_domain_config_uses_repom_logging_paths() -> None:
    from fast_domain.config import FastDomainConfig

    config = FastDomainConfig()
    config.root_path = str(Path.cwd())

    assert config.log_path == str(Path(config.data_path) / "logs")
    assert config.log_file == ("test" if config.exec_env == "test" else "main")
    assert config.log_file_path == str(Path(config.log_path) / config.log_file)


def test_fast_domain_logging_wrapper_is_removed() -> None:
    assert importlib.util.find_spec("fast_domain.logging") is None


def test_fast_domain_routes_logger_uses_fast_domain_namespace() -> None:
    from fast_domain.routes import logger

    assert logger.name == "fast_domain.routes"


def test_hook_config_enables_postgres_auto_start_for_dev() -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    config = FastDomainConfig()
    config.exec_env = "dev"

    config = hook_config(config)

    assert config.db.postgres_docker_auto_start is True
    assert config.db.postgres_docker_start_timeout == 30


def test_hook_config_disables_postgres_auto_start_for_tests() -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    config = FastDomainConfig()
    config.exec_env = "test"

    config = hook_config(config)

    assert config.db.postgres_docker_auto_start is False


def test_hook_config_applies_asset_purge_retention_env(monkeypatch) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    monkeypatch.setenv("FAST_DOMAIN_ASSET_PURGE_RETENTION_DAYS", "0")

    config = hook_config(FastDomainConfig())

    assert config.assets.purge_retention_days == 0


def test_hook_config_applies_youtube_api_key_env(monkeypatch) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    monkeypatch.setenv("FAST_DOMAIN_YOUTUBE_API_KEY", "test-youtube-api-key")

    config = hook_config(FastDomainConfig())

    assert config.assets.youtube_api_key == "test-youtube-api-key"


def test_hook_config_applies_server_port_env(monkeypatch) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    monkeypatch.setenv("FAST_DOMAIN_SERVER_PORT", "8111")

    config = hook_config(FastDomainConfig())

    assert config.server_port == 8111


def test_hook_config_applies_repom_redis_port_env(monkeypatch) -> None:
    from repom.config import RepomConfig

    from fast_domain.config_hook import hook_config

    monkeypatch.setenv("REDIS_PORT", "6399")

    config = hook_config(RepomConfig())

    assert config.redis.port == 6399


def test_hook_config_keeps_fast_domain_redis_default_without_env(monkeypatch) -> None:
    from repom.config import RepomConfig

    from fast_domain.config_hook import hook_config

    monkeypatch.delenv("REDIS_PORT", raising=False)

    config = hook_config(RepomConfig())

    assert config.redis.port == 6381


def test_get_config_from_hook_raises_on_missing_function(monkeypatch) -> None:
    from basekit.config_hook import Config, ConfigHookLoadError, get_config_from_hook

    monkeypatch.setenv("CONFIG_HOOK", "fast_domain.config_hook:not_found")

    try:
        get_config_from_hook(Config(root_path=str(Path.cwd())))
    except ConfigHookLoadError as exc:
        assert "not_found" in str(exc)
        assert "CONFIG_HOOK='fast_domain.config_hook:not_found'" in str(exc)
    else:
        raise AssertionError("Expected ConfigHookLoadError")

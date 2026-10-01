from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPOM_RUNTIME_ENV_NAMES = (
    "DB_TYPE",
    "REPOM_DATABASE_URL",
    "DATABASE_URL",
    "SQLALCHEMY_ECHO",
    "SQLALCHEMY_ECHO_LEVEL",
    "SQLALCHEMY_POOL_SIZE",
    "SQLALCHEMY_MAX_OVERFLOW",
    "SQLALCHEMY_POOL_TIMEOUT",
    "SQLALCHEMY_POOL_RECYCLE",
    "SQLALCHEMY_POOL_PRE_PING",
    "POSTGRES_USER",
    "POSTGRES_PASSWORD",
    "POSTGRES_HOST",
    "POSTGRES_PORT",
    "PGADMIN_DEFAULT_EMAIL",
    "PGADMIN_DEFAULT_PASSWORD",
    "REDIS_HOST",
    "REDIS_PORT",
    "REDIS_PASSWORD",
    "REDIS_DB",
    "SQLITE_DB_PATH",
    "SQLITE_DB_FILE",
    "SQLITE_USE_IN_MEMORY_FOR_TESTS",
    "SQLITE_USE_FILE_DB",
)

DOCKER_AUTOSTART_ENV_NAMES = (
    "FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START",
    "FAST_DOMAIN_POSTGRES_DOCKER_START_TIMEOUT",
    "FAST_DOMAIN_REDIS_DOCKER_AUTO_START",
    "FAST_DOMAIN_REDIS_DOCKER_START_TIMEOUT",
)

SERVER_ENV_NAMES = (
    "FAST_DOMAIN_SERVER_PORT",
    "FAST_DOMAIN_UVICORN_TIMEOUT_KEEP_ALIVE",
    "FAST_DOMAIN_UVICORN_LIMIT_CONCURRENCY",
    "FAST_DOMAIN_UVICORN_BACKLOG",
)


class FakeResource:
    RLIMIT_NOFILE = 7
    RLIM_INFINITY = -1

    def __init__(self, soft_limit: int):
        self.soft_limit = soft_limit

    def getrlimit(self, limit: int) -> tuple[int, int]:
        assert limit == self.RLIMIT_NOFILE
        return self.soft_limit, self.soft_limit


def _clear_repom_runtime_env(monkeypatch) -> None:
    for name in REPOM_RUNTIME_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


def _clear_docker_autostart_env(monkeypatch) -> None:
    for name in DOCKER_AUTOSTART_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


def _clear_server_env(monkeypatch) -> None:
    for name in SERVER_ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


def test_hook_config_runtime_check_for_repom_uses_sqlite() -> None:
    from repom.config import RepomConfig

    from fast_domain.config_hook import hook_config_runtime_check

    config = hook_config_runtime_check(RepomConfig())

    assert config.db_type == "sqlite"
    assert config.pgadmin.container.enabled is False
    assert config.db_name == "fast_domain"
    assert config.alembic_script_location == "submod/repom/alembic"


@pytest.mark.parametrize(
    ("exec_env", "expected_db_type", "expected_auto_start"),
    [
        ("TEST", "sqlite", False),
        (" test ", "sqlite", False),
        ("dev", "postgres", True),
        ("prod", "postgres", True),
    ],
)
def test_hook_config_normalizes_exec_env_for_database_settings(
    monkeypatch,
    exec_env,
    expected_db_type,
    expected_auto_start,
) -> None:
    from repom.config import RepomConfig

    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    _clear_repom_runtime_env(monkeypatch)
    _clear_docker_autostart_env(monkeypatch)

    repom_config = hook_config(RepomConfig(exec_env=exec_env))
    fast_domain_config = hook_config(FastDomainConfig(exec_env=exec_env))

    assert repom_config.db_type == expected_db_type
    assert fast_domain_config.db.postgres_docker_auto_start is expected_auto_start


def test_hook_config_runs_repom_overrides_after_fast_domain_helpers(monkeypatch) -> None:
    from repom.config import RepomConfig

    import fast_domain.config_hook as config_hook_module
    from fast_domain.config import FastDomainConfig

    calls = []
    for name in (
        "apply_server_env_overrides",
        "apply_asset_env_overrides",
        "apply_egress_env_overrides",
        "apply_docker_autostart_env_overrides",
        "apply_repom_env_overrides",
        "apply_model_settings",
    ):
        monkeypatch.setattr(
            config_hook_module,
            name,
            lambda config, name=name: calls.append(name),
        )

    config_hook_module.hook_config(RepomConfig())

    assert calls == [
        "apply_server_env_overrides",
        "apply_asset_env_overrides",
        "apply_egress_env_overrides",
        "apply_docker_autostart_env_overrides",
        "apply_repom_env_overrides",
        "apply_model_settings",
    ]

    calls.clear()
    config_hook_module.hook_config(FastDomainConfig())

    assert calls == [
        "apply_server_env_overrides",
        "apply_asset_env_overrides",
        "apply_egress_env_overrides",
        "apply_docker_autostart_env_overrides",
        "apply_model_settings",
    ]


def test_hook_config_runtime_check_for_fast_domain_disables_arq_autostart() -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config_runtime_check

    config = hook_config_runtime_check(FastDomainConfig())

    assert config.assets.enable is True
    assert config.tasks.enable is False
    assert config.arq.enable is False
    assert config.db.postgres_docker_auto_start is False
    assert config.arq.redis_docker_auto_start is False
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


def test_hook_config_enables_postgres_auto_start_for_dev(monkeypatch) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    _clear_docker_autostart_env(monkeypatch)
    config = FastDomainConfig()
    config.exec_env = "dev"

    config = hook_config(config)

    assert config.db.postgres_docker_auto_start is True
    assert config.db.postgres_docker_start_timeout == 30


def test_hook_config_disables_postgres_auto_start_for_tests(monkeypatch) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    _clear_docker_autostart_env(monkeypatch)
    config = FastDomainConfig()
    config.exec_env = "test"

    config = hook_config(config)

    assert config.db.postgres_docker_auto_start is False


def test_hook_config_applies_postgres_docker_auto_start_env_false(
    monkeypatch,
) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    _clear_docker_autostart_env(monkeypatch)
    monkeypatch.setenv("FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START", "false")

    config = FastDomainConfig()
    config.exec_env = "dev"

    config = hook_config(config)

    assert config.db.postgres_docker_auto_start is False


def test_hook_config_applies_postgres_docker_auto_start_env_true(
    monkeypatch,
) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    _clear_docker_autostart_env(monkeypatch)
    monkeypatch.setenv("FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START", "true")

    config = FastDomainConfig()
    config.exec_env = "test"

    config = hook_config(config)

    assert config.db.postgres_docker_auto_start is True


def test_hook_config_applies_redis_docker_auto_start_env_false(monkeypatch) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    _clear_docker_autostart_env(monkeypatch)
    monkeypatch.setenv("FAST_DOMAIN_REDIS_DOCKER_AUTO_START", "false")

    config = hook_config(FastDomainConfig())

    assert config.arq.redis_docker_auto_start is False


def test_hook_config_applies_redis_docker_auto_start_env_true(monkeypatch) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    _clear_docker_autostart_env(monkeypatch)
    monkeypatch.setenv("FAST_DOMAIN_REDIS_DOCKER_AUTO_START", "true")

    config = hook_config(FastDomainConfig())

    assert config.arq.redis_docker_auto_start is True


def test_hook_config_applies_docker_auto_start_timeout_env(monkeypatch) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    _clear_docker_autostart_env(monkeypatch)
    monkeypatch.setenv("FAST_DOMAIN_POSTGRES_DOCKER_START_TIMEOUT", "45")
    monkeypatch.setenv("FAST_DOMAIN_REDIS_DOCKER_START_TIMEOUT", "12")

    config = hook_config(FastDomainConfig())

    assert config.db.postgres_docker_start_timeout == 45
    assert config.arq.redis_docker_start_timeout == 12


def test_hook_config_rejects_invalid_docker_auto_start_bool(monkeypatch) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    _clear_docker_autostart_env(monkeypatch)
    monkeypatch.setenv("FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START", "sometimes")

    try:
        hook_config(FastDomainConfig())
    except ValueError as exc:
        assert "FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START must be a boolean value" in str(
            exc
        )
    else:
        raise AssertionError("Expected ValueError")


def test_hook_config_rejects_invalid_docker_auto_start_timeout(monkeypatch) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    _clear_docker_autostart_env(monkeypatch)
    monkeypatch.setenv("FAST_DOMAIN_REDIS_DOCKER_START_TIMEOUT", "0")

    try:
        hook_config(FastDomainConfig())
    except ValueError as exc:
        assert "FAST_DOMAIN_REDIS_DOCKER_START_TIMEOUT must be a positive integer" in str(
            exc
        )
    else:
        raise AssertionError("Expected ValueError")


def test_docker_autostart_env_overrides_ignore_repom_config(monkeypatch) -> None:
    from repom.config import RepomConfig

    from fast_domain.config_hooks.docker_autostart import (
        apply_docker_autostart_env_overrides,
    )

    _clear_docker_autostart_env(monkeypatch)
    monkeypatch.setenv("FAST_DOMAIN_POSTGRES_DOCKER_AUTO_START", "false")

    config = RepomConfig()

    apply_docker_autostart_env_overrides(config)

    assert config.package_name == "repom"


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

    _clear_server_env(monkeypatch)
    monkeypatch.setenv("FAST_DOMAIN_SERVER_PORT", "8111")

    config = hook_config(FastDomainConfig())

    assert config.server_port == 8111


def test_hook_config_applies_uvicorn_tuning_env(monkeypatch) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    _clear_server_env(monkeypatch)
    monkeypatch.setenv("FAST_DOMAIN_UVICORN_TIMEOUT_KEEP_ALIVE", "2")
    monkeypatch.setenv("FAST_DOMAIN_UVICORN_LIMIT_CONCURRENCY", "128")
    monkeypatch.setenv("FAST_DOMAIN_UVICORN_BACKLOG", "256")

    config = hook_config(FastDomainConfig())

    assert config.uvicorn_timeout_keep_alive == 2
    assert config.uvicorn_limit_concurrency == 128
    assert config.uvicorn_backlog == 256


def test_apply_server_env_overrides_derives_uvicorn_limit_concurrency_from_nofile(
    monkeypatch,
) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hooks import server as server_config_hook

    _clear_server_env(monkeypatch)
    monkeypatch.setattr(server_config_hook, "resource", FakeResource(1024))

    config = FastDomainConfig()

    server_config_hook.apply_server_env_overrides(config)

    assert config.uvicorn_limit_concurrency == 512


def test_apply_server_env_overrides_clamps_derived_uvicorn_limit_concurrency(
    monkeypatch,
) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hooks import server as server_config_hook

    _clear_server_env(monkeypatch)

    low_config = FastDomainConfig()
    monkeypatch.setattr(server_config_hook, "resource", FakeResource(100))
    server_config_hook.apply_server_env_overrides(low_config)

    high_config = FastDomainConfig()
    monkeypatch.setattr(server_config_hook, "resource", FakeResource(100_000))
    server_config_hook.apply_server_env_overrides(high_config)

    assert low_config.uvicorn_limit_concurrency == 128
    assert high_config.uvicorn_limit_concurrency == 8192


def test_apply_server_env_overrides_keeps_explicit_uvicorn_limit_concurrency(
    monkeypatch,
) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hooks import server as server_config_hook

    _clear_server_env(monkeypatch)
    monkeypatch.setattr(server_config_hook, "resource", FakeResource(1024))

    config = FastDomainConfig()
    config.set_uvicorn_limit_concurrency(250)

    server_config_hook.apply_server_env_overrides(config)

    assert config.uvicorn_limit_concurrency == 250


def test_apply_server_env_overrides_keeps_env_uvicorn_limit_concurrency(
    monkeypatch,
) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hooks import server as server_config_hook

    _clear_server_env(monkeypatch)
    monkeypatch.setenv("FAST_DOMAIN_UVICORN_LIMIT_CONCURRENCY", "333")
    monkeypatch.setattr(server_config_hook, "resource", FakeResource(1024))

    config = FastDomainConfig()

    server_config_hook.apply_server_env_overrides(config)

    assert config.uvicorn_limit_concurrency == 333


def test_apply_server_env_overrides_keeps_unset_uvicorn_limit_without_nofile(
    monkeypatch,
) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hooks import server as server_config_hook

    _clear_server_env(monkeypatch)
    monkeypatch.setattr(server_config_hook, "resource", object())

    config = FastDomainConfig()

    server_config_hook.apply_server_env_overrides(config)

    assert config.uvicorn_limit_concurrency is None


def test_hook_config_rejects_invalid_uvicorn_tuning_env(monkeypatch) -> None:
    from fast_domain.config import FastDomainConfig
    from fast_domain.config_hook import hook_config

    _clear_server_env(monkeypatch)
    monkeypatch.setenv("FAST_DOMAIN_UVICORN_LIMIT_CONCURRENCY", "0")

    try:
        hook_config(FastDomainConfig())
    except ValueError as exc:
        assert "FAST_DOMAIN_UVICORN_LIMIT_CONCURRENCY must be greater than 0" in str(
            exc
        )
    else:
        raise AssertionError("Expected ValueError")


def test_hook_config_applies_repom_database_env_overrides(monkeypatch) -> None:
    from repom.config import RepomConfig

    from fast_domain.config_hook import hook_config

    _clear_repom_runtime_env(monkeypatch)
    monkeypatch.setenv("DB_TYPE", "sqlite")
    monkeypatch.setenv("REPOM_DATABASE_URL", "sqlite:///custom.sqlite3")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://ignored")
    monkeypatch.setenv("SQLALCHEMY_ECHO", "true")
    monkeypatch.setenv("SQLALCHEMY_ECHO_LEVEL", "DEBUG")
    monkeypatch.setenv("SQLALCHEMY_POOL_SIZE", "14")
    monkeypatch.setenv("SQLALCHEMY_MAX_OVERFLOW", "4")
    monkeypatch.setenv("SQLALCHEMY_POOL_TIMEOUT", "6")
    monkeypatch.setenv("SQLALCHEMY_POOL_RECYCLE", "180")
    monkeypatch.setenv("SQLALCHEMY_POOL_PRE_PING", "false")

    config = hook_config(RepomConfig())

    assert config.db_type == "sqlite"
    assert config.db_url == "sqlite:///custom.sqlite3"
    assert config.enable_sqlalchemy_echo is True
    assert config.sqlalchemy_echo_level == "DEBUG"
    assert config.db_pool_size == 14
    assert config.db_max_overflow == 4
    assert config.db_pool_timeout == 6
    assert config.db_pool_recycle == 180
    assert config.db_pool_pre_ping is False


def test_hook_config_applies_repom_postgres_env_overrides(monkeypatch) -> None:
    from repom.config import RepomConfig

    from fast_domain.config_hook import hook_config

    _clear_repom_runtime_env(monkeypatch)
    monkeypatch.setenv("POSTGRES_USER", "env_user")
    monkeypatch.setenv("POSTGRES_PASSWORD", "env_password")
    monkeypatch.setenv("POSTGRES_HOST", "db.example.test")
    monkeypatch.setenv("POSTGRES_PORT", "15432")

    config = hook_config(RepomConfig())

    assert config.postgres.user == "env_user"
    assert config.postgres.password == "env_password"
    assert config.postgres.host == "db.example.test"
    assert config.postgres.port == 15432


def test_hook_config_applies_repom_pgadmin_env_overrides(monkeypatch) -> None:
    from repom.config import RepomConfig

    from fast_domain.config_hook import hook_config

    _clear_repom_runtime_env(monkeypatch)
    monkeypatch.setenv("PGADMIN_DEFAULT_EMAIL", "admin@example.test")
    monkeypatch.setenv("PGADMIN_DEFAULT_PASSWORD", "pgadmin-password")

    config = hook_config(RepomConfig())

    assert config.pgadmin.email == "admin@example.test"
    assert config.pgadmin.password == "pgadmin-password"


def test_hook_config_applies_repom_redis_env_overrides(monkeypatch) -> None:
    from repom.config import RepomConfig

    from fast_domain.config_hook import hook_config

    _clear_repom_runtime_env(monkeypatch)
    monkeypatch.setenv("REDIS_HOST", "redis.example.test")
    monkeypatch.setenv("REDIS_PORT", "6399")
    monkeypatch.setenv("REDIS_PASSWORD", "redis-password")
    monkeypatch.setenv("REDIS_DB", "2")

    config = hook_config(RepomConfig())

    assert config.redis.host == "redis.example.test"
    assert config.redis.port == 6399
    assert config.redis.password == "redis-password"
    assert config.redis.database == 2


def test_hook_config_applies_repom_sqlite_env_overrides(monkeypatch) -> None:
    from repom.config import RepomConfig

    from fast_domain.config_hook import hook_config

    _clear_repom_runtime_env(monkeypatch)
    monkeypatch.setenv("SQLITE_DB_PATH", "custom/data")
    monkeypatch.setenv("SQLITE_DB_FILE", "custom.sqlite3")
    monkeypatch.setenv("SQLITE_USE_IN_MEMORY_FOR_TESTS", "false")

    config = hook_config(RepomConfig())

    assert config.sqlite.db_path == "custom/data"
    assert config.sqlite.db_file == "custom.sqlite3"
    assert config.sqlite.use_in_memory_for_tests is False


def test_hook_config_keeps_fast_domain_redis_default_without_env(monkeypatch) -> None:
    from repom.config import RepomConfig

    from fast_domain.config_hook import hook_config

    _clear_repom_runtime_env(monkeypatch)

    config = hook_config(RepomConfig())

    assert config.redis.port == 26381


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

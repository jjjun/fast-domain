"""Unit Tests for Arq Config integration with Repom."""

import pytest
from repom.config import RepomConfig

from fast_domain.arq.config import ArqConfig
from fast_domain.config import config as fast_domain_config
from fast_domain.config_hook import hook_config


@pytest.fixture
def hooked_repom_config(monkeypatch) -> RepomConfig:
    # Repom applies environment overrides after the hook defaults, so clear them.
    for name in (
        "REDIS_HOST",
        "REDIS_PORT",
        "REDIS_HOST_PORT",
        "REDIS_PASSWORD",
        "REDIS_DB",
    ):
        monkeypatch.delenv(name, raising=False)

    return hook_config(RepomConfig())


class TestArqConfigIntegration:
    """fast-domain と repom の Config 統合テスト"""

    def test_redis_container_name_is_fast_domain_redis(self, hooked_repom_config):
        """Redis コンテナ名が fast_domain_redis に設定されているか"""
        assert hooked_repom_config.redis.container.container_name == "fast_domain_redis"
        assert (
            hooked_repom_config.redis.container.get_container_name()
            == "fast_domain_redis"
        )

    def test_redis_host_from_repom_config(self, hooked_repom_config):
        """Redis host が repom_config から参照可能で有効な文字列か"""
        # The hook deliberately does not set Redis host; validate Repom's default.
        host = hooked_repom_config.redis.host
        assert isinstance(host, str)
        assert len(host) > 0

    def test_redis_port_from_repom_config(self, hooked_repom_config):
        """Redis port が repom_config から参照可能で有効なポート番号か"""
        assert hooked_repom_config.redis.port == 26381

    def test_redis_database_from_repom_config(self, hooked_repom_config):
        """Redis database が repom_config から参照可能か"""
        assert hooked_repom_config.redis.database == 0

    def test_arq_enable_flag(self):
        """Arq enable フラグが正しく設定されているか"""
        assert fast_domain_config.arq.enable in (True, False)

    def test_arq_redis_docker_auto_start_flag(self):
        """Arq redis_docker_auto_start フラグが正しく設定されているか"""
        assert isinstance(fast_domain_config.arq.redis_docker_auto_start, bool)

    def test_arq_redis_docker_start_timeout(self):
        """Arq redis_docker_start_timeout が正の整数か"""
        assert isinstance(fast_domain_config.arq.redis_docker_start_timeout, int)
        assert fast_domain_config.arq.redis_docker_start_timeout > 0

    def test_arq_worker_module_uses_builder_entrypoint(self):
        """Arq worker module should point to the builder-backed entrypoint."""
        assert (
            fast_domain_config.arq.worker_module
            == "fast_domain.arq.worker.WorkerSettings"
        )

    def test_arq_config_defaults(self):
        """ArqConfig defaults should match the documented worker entrypoint.

        Redis 接続値 (host / port / database) は ArqConfig が保持しないため
        ここでは検証しない (issue #134)。 接続値は ``repom.config.config.redis``
        を直接参照する。
        """
        config = ArqConfig()

        assert config.enable is False
        assert config.redis_docker_start_timeout == 30
        assert config.worker_module == "fast_domain.arq.worker.WorkerSettings"

    def test_arq_config_does_not_redefine_redis_connection_fields(self):
        """ArqConfig は Redis 接続フィールドを持たない (issue #134)。"""
        config = ArqConfig()
        for attr in ("redis_host", "redis_port", "redis_database", "cron_enabled"):
            assert not hasattr(config, attr), (
                f"ArqConfig should not define {attr}; "
                "Redis connection values live on repom.config.config.redis, "
                "and cron mode is a worker launch flag"
            )

    def test_fast_domain_config_root_path_set(self):
        """fast-domain の root_path が正しく設定されているか"""
        assert fast_domain_config.root_path is not None
        assert len(fast_domain_config.root_path) > 0

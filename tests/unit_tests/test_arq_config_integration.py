"""Unit Tests for Arq Config integration with Repom."""

from repom.config import config as repom_config

from fast_domain.arq.config import ArqConfig
from fast_domain.config import config as fast_domain_config


class TestArqConfigIntegration:
    """fast-domain と repom の Config 統合テスト"""

    def test_redis_container_name_is_fast_domain_redis(self):
        """Redis コンテナ名が fast_domain_redis に設定されているか"""
        assert repom_config.redis.container.container_name == "fast_domain_redis"
        assert repom_config.redis.container.get_container_name() == "fast_domain_redis"

    def test_redis_host_from_repom_config(self):
        """Redis host が repom_config から参照可能で有効な文字列か"""
        host = repom_config.redis.host
        assert isinstance(host, str)
        assert len(host) > 0

    def test_redis_port_from_repom_config(self):
        """Redis port が repom_config から参照可能で有効なポート番号か"""
        port = repom_config.redis.port
        assert isinstance(port, int)
        assert 1 <= port <= 65535

    def test_redis_database_from_repom_config(self):
        """Redis database が repom_config から参照可能か"""
        expected_db = repom_config.redis.database
        assert expected_db == 0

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
        assert config.cron_enabled is True

    def test_arq_config_does_not_redefine_redis_connection_fields(self):
        """ArqConfig は Redis 接続フィールドを持たない (issue #134)。"""
        config = ArqConfig()
        for attr in ("redis_host", "redis_port", "redis_database"):
            assert not hasattr(config, attr), (
                f"ArqConfig should not redefine {attr}; "
                "Redis connection values live on repom.config.config.redis"
            )

    def test_fast_domain_config_root_path_set(self):
        """fast-domain の root_path が正しく設定されているか"""
        assert fast_domain_config.root_path is not None
        assert len(fast_domain_config.root_path) > 0
